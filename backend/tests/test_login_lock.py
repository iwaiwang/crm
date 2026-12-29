"""Exercise account locking using real SQLite connections and the auth APIs."""
import asyncio
from datetime import datetime, timedelta

import pyotp
import pytest

from app import database
from app.config import settings
from app.models.user import User
from app.services import login_lock
from app.utils.rate_limit import reset_rate_limits
from test_security_hardening import PASSWORD, _bearer, _create_user

pytestmark = pytest.mark.asyncio


async def login(client, ip=1, password="wrong-password", username="alice"):
    return await client.post(
        "/api/auth/login",
        json={"username": username, "password": password},
        headers={"X-Forwarded-For": f"192.0.2.{ip}"},
    )


async def read_user(maker, user_id):
    async with maker() as session:
        return await session.get(User, user_id)


async def test_cross_ip_restart_admin_notice_and_expiry(
    client, db_session_maker, monkeypatch
):
    monkeypatch.setattr(settings, "TRUST_PROXY_HEADERS", True)
    now = datetime(2026, 1, 2, 3, 4, 5)
    monkeypatch.setattr(login_lock, "utc_now", lambda: now)

    alice_id = await _create_user(db_session_maker)
    await _create_user(db_session_maker, username="admin", role="admin")
    admin = _bearer((await login(client, password=PASSWORD, username="admin")).json()["access_token"])
    preexisting = (await login(client, password=PASSWORD)).json()
    for ip in range(1, 5):
        assert (await login(client, ip)).status_code == 401
    alice = await read_user(db_session_maker, alice_id)
    assert alice.login_failure_count == 4
    assert alice.login_locked_until is None

    # Reopen the database and discard all process-local limiter state.
    await db_session_maker.kw["bind"].dispose()
    reset_rate_limits()
    assert (await login(client, 5)).status_code == 423
    frozen_at = now
    deadline = frozen_at + timedelta(hours=24)
    now = deadline - timedelta(microseconds=1)
    await db_session_maker.kw["bind"].dispose()
    reset_rate_limits()
    for _ in range(6):
        assert (await login(client, 6, PASSWORD)).status_code == 423
    refresh = await client.post(
        "/api/auth/refresh", json={"refresh_token": preexisting["refresh_token"]}
    )
    assert refresh.status_code == 423
    alice = await read_user(db_session_maker, alice_id)
    assert alice.login_failure_count == 5
    assert alice.login_locked_until == deadline

    listing = await client.get("/api/users", headers=admin)
    assert listing.status_code == 200
    row = next(row for row in listing.json() if row["id"] == alice_id)
    assert row["username"] == "alice"
    assert row["is_active"] is True
    assert row["login_lock"] == {
        "reason": "连续5次登录验证失败",
        "locked_at": frozen_at.isoformat() + "Z",
        "locked_until": deadline.isoformat() + "Z",
    }
    detail = await client.get(f"/api/users/{alice_id}", headers=admin)
    assert detail.json()["login_lock"] == row["login_lock"]
    assert (await client.get("/api/users", headers=_bearer(preexisting["access_token"]))).status_code == 403

    now = deadline
    assert (await client.get(f"/api/users/{alice_id}", headers=admin)).json()["login_lock"] is None
    assert (await login(client, 6)).status_code == 401
    assert (await read_user(db_session_maker, alice_id)).login_failure_count == 1
    assert (await login(client, 6, PASSWORD)).status_code == 200
    assert (await read_user(db_session_maker, alice_id)).login_failure_count == 0


async def test_rate_limited_requests_do_not_increment(client, db_session_maker, monkeypatch):
    monkeypatch.setattr(settings, "LOGIN_MAX_ATTEMPTS", 2)
    monkeypatch.setattr(settings, "TRUST_PROXY_HEADERS", True)
    user_id = await _create_user(db_session_maker)
    for _ in range(2):
        assert (await login(client)).status_code == 401
    assert (await login(client)).status_code == 429
    assert (await login(client, password=PASSWORD)).status_code == 429
    assert (await read_user(db_session_maker, user_id)).login_failure_count == 2
    assert (await login(client, 2, PASSWORD)).status_code == 200
    for ip in range(3, 7):
        assert (await login(client, ip)).status_code == 401
    assert (await login(client, 7)).status_code == 423


async def test_password_and_login_2fa_share_streak(client, db_session_maker, monkeypatch):
    monkeypatch.setattr(settings, "TRUST_PROXY_HEADERS", True)
    secret = pyotp.random_base32()
    user_id = await _create_user(db_session_maker, totp_secret=secret)
    monkeypatch.setattr("app.api.auth.verify_totp_code", lambda secret, code: code == "123456")

    async def verify(token, code, ip):
        return await client.post(
            "/api/auth/2fa/verify",
            json={"token": token, "code": code},
            headers={"X-Forwarded-For": f"192.0.2.{ip}"},
        )

    assert (await login(client)).status_code == 401
    challenge = (await login(client, password=PASSWORD)).json()["temp_token"]
    assert (await read_user(db_session_maker, user_id)).login_failure_count == 1
    assert (await verify(challenge, "000000", 2)).status_code == 400
    assert (await verify(challenge, "123456", 2)).status_code == 200
    assert (await read_user(db_session_maker, user_id)).login_failure_count == 0

    for ip in range(3, 7):
        assert (await login(client, ip)).status_code == 401
    challenge = (await login(client, 7, PASSWORD)).json()["temp_token"]
    assert (await verify(challenge, "000000", 8)).status_code == 423
    assert (await verify(challenge, "123456", 9)).status_code == 423
    assert (await read_user(db_session_maker, user_id)).login_failure_count == 5


async def test_concurrent_failures_freeze_once(client, db_session_maker, monkeypatch):
    monkeypatch.setattr(settings, "TRUST_PROXY_HEADERS", True)
    user_id = await _create_user(db_session_maker)
    responses = await asyncio.gather(*(login(client, ip) for ip in range(1, 13)))
    assert sorted(response.status_code for response in responses) == [401] * 4 + [423] * 8
    user = await read_user(db_session_maker, user_id)
    assert user.login_failure_count == 5
    assert user.login_locked_until - user.login_locked_at == timedelta(hours=24)


async def test_manual_disable_remains_after_auto_lock_expires(
    client, db_session_maker, monkeypatch
):
    user_id = await _create_user(db_session_maker)
    await _create_user(db_session_maker, username="admin", role="admin")
    admin = _bearer((await login(client, password=PASSWORD, username="admin")).json()["access_token"])
    for _ in range(4):
        assert (await login(client)).status_code == 401
    assert (await login(client)).status_code == 423
    assert (await client.put(f"/api/users/{user_id}", json={"is_active": False}, headers=admin)).status_code == 200
    user = await read_user(db_session_maker, user_id)
    monkeypatch.setattr(login_lock, "utc_now", lambda: user.login_locked_until)
    reset_rate_limits()
    assert (await login(client, password=PASSWORD)).status_code == 400
    assert (await login(client)).status_code == 401
    detail = (await client.get(f"/api/users/{user_id}", headers=admin)).json()
    assert detail["is_active"] is False
    assert detail["login_lock"] is None
    assert (await read_user(db_session_maker, user_id)).login_failure_count == 5


async def test_migrates_existing_users_without_changing_manual_state(
    db_session_maker, tmp_path, monkeypatch
):
    user_id = await _create_user(db_session_maker)
    engine = db_session_maker.kw["bind"]
    async with engine.begin() as conn:
        await conn.exec_driver_sql("UPDATE users SET is_active = 0")
        for column in ("login_failure_count", "login_locked_at", "login_locked_until"):
            await conn.exec_driver_sql(f"ALTER TABLE users DROP COLUMN {column}")
    # The legacy migration reads the crm.db basename in DATA_DIR.
    await engine.dispose()
    (tmp_path / "crm-test.db").rename(tmp_path / "crm.db")
    monkeypatch.setattr(database, "DATA_DIR", tmp_path)
    await database.auto_migrate_columns()
    (tmp_path / "crm.db").rename(tmp_path / "crm-test.db")
    user = await read_user(db_session_maker, user_id)
    assert user.is_active is False
    assert user.login_failure_count is None
    assert user.login_locked_at is None
    assert user.login_locked_until is None
