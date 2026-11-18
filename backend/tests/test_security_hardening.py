"""Security regression tests for the JWT/2FA hardening work."""
import json
import uuid
from datetime import datetime, timedelta

import pyotp
import pytest
from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import select

from app.api.contracts import _resolve_contract_upload
from app.config import Settings, settings
from app.models.audit_log import AuditLog
from app.models.refresh_token import RefreshToken
from app.models.user import User
from app.services.refresh_tokens import hash_refresh_token
from app.utils.auth import create_access_token, get_password_hash

PASSWORD = "secret123"


async def _create_user(
    maker,
    username="alice",
    role="user",
    permissions=None,
    totp_secret=None,
):
    async with maker() as session:
        user = User(
            id=str(uuid.uuid4()),
            username=username,
            password_hash=get_password_hash(PASSWORD),
            role=role,
            is_active=True,
            menu_permissions=json.dumps(permissions or []),
            totp_secret=totp_secret,
            totp_enabled=bool(totp_secret),
        )
        session.add(user)
        await session.commit()
        return user.id


async def _login(client, username="alice", password=PASSWORD):
    return await client.post(
        "/api/auth/login",
        json={"username": username, "password": password},
    )


def _bearer(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


# ── SECRET_KEY 配置 ───────────────────────────────────────────

def test_config_rejects_leaked_default_secret():
    with pytest.raises(ValidationError):
        Settings(SECRET_KEY="your-secret-key-change-in-production", _env_file=None)


def test_config_rejects_short_secret():
    with pytest.raises(ValidationError):
        Settings(SECRET_KEY="short", _env_file=None)


def test_config_accepts_strong_secret():
    configured = Settings(SECRET_KEY="s" * 48, _env_file=None)
    assert configured.SECRET_KEY == "s" * 48


def test_config_rejects_stale_24h_access_token_lifetime():
    # 旧 .env 里的 1440 分钟不能悄悄覆盖新的 2 小时策略
    with pytest.raises(ValidationError):
        Settings(
            SECRET_KEY="s" * 48,
            ACCESS_TOKEN_EXPIRE_MINUTES=1440,
            _env_file=None,
        )


# ── 令牌类型与 2FA 声明 ───────────────────────────────────────

@pytest.mark.asyncio
async def test_temp_2fa_token_cannot_access_api(client, db_session_maker):
    user_id = await _create_user(db_session_maker)
    temp_token = create_access_token(
        {"sub": user_id},
        timedelta(minutes=5),
        token_type="2fa_temp",
    )

    response = await client.get("/api/auth/me", headers=_bearer(temp_token))

    assert response.status_code == 401


@pytest.mark.asyncio
async def test_admin_access_token_requires_2fa_claim(client, db_session_maker):
    secret = pyotp.random_base32()
    user_id = await _create_user(
        db_session_maker, username="admin", role="admin", totp_secret=secret
    )
    token = create_access_token(
        {"sub": user_id, "username": "admin"}, timedelta(minutes=5)
    )

    response = await client.get("/api/auth/me", headers=_bearer(token))

    assert response.status_code == 401


@pytest.mark.asyncio
async def test_admin_token_with_2fa_claim_is_accepted(client, db_session_maker):
    secret = pyotp.random_base32()
    user_id = await _create_user(
        db_session_maker, username="admin", role="admin", totp_secret=secret
    )
    token = create_access_token(
        {"sub": user_id, "username": "admin", "2fa_verified": True},
        timedelta(minutes=5),
    )

    response = await client.get("/api/auth/me", headers=_bearer(token))

    assert response.status_code == 200


# ── 登录 / 2FA / 刷新令牌 ─────────────────────────────────────

@pytest.mark.asyncio
async def test_login_requires_totp_for_enabled_user(client, db_session_maker):
    secret = pyotp.random_base32()
    await _create_user(
        db_session_maker, username="admin", role="admin", totp_secret=secret
    )

    response = await _login(client, "admin")

    data = response.json()
    assert response.status_code == 200
    assert data["require_2fa"] is True
    assert data["access_token"] is None
    assert data["temp_token"]


@pytest.mark.asyncio
async def test_2fa_temp_token_invalidated_by_token_version(
    client, db_session_maker
):
    secret = pyotp.random_base32()
    user_id = await _create_user(
        db_session_maker, username="admin2", role="admin", totp_secret=secret
    )
    login_response = await _login(client, "admin2")
    temp_token = login_response.json()["temp_token"]

    async with db_session_maker() as session:
        user = await session.get(User, user_id)
        user.token_version = (user.token_version or 0) + 1
        await session.commit()

    response = await client.post(
        "/api/auth/2fa/verify",
        json={"token": temp_token, "code": pyotp.TOTP(secret).now()},
    )

    assert response.status_code == 401


@pytest.mark.asyncio
async def test_full_2fa_login_issues_access_and_refresh(client, db_session_maker):
    secret = pyotp.random_base32()
    await _create_user(
        db_session_maker, username="admin", role="admin", totp_secret=secret
    )
    login_response = await _login(client, "admin")
    temp_token = login_response.json()["temp_token"]

    response = await client.post(
        "/api/auth/2fa/verify",
        json={"token": temp_token, "code": pyotp.TOTP(secret).now()},
    )

    data = response.json()
    assert response.status_code == 200
    assert data["access_token"]
    assert data["refresh_token"]
    assert data["user"]["username"] == "admin"

    me = await client.get("/api/auth/me", headers=_bearer(data["access_token"]))
    assert me.status_code == 200


@pytest.mark.asyncio
async def test_refresh_rotates_and_grace_allows_concurrent_tabs(
    client, db_session_maker
):
    await _create_user(db_session_maker)
    login_response = await _login(client)
    first_refresh = login_response.json()["refresh_token"]

    rotated = await client.post(
        "/api/auth/refresh", json={"refresh_token": first_refresh}
    )
    assert rotated.status_code == 200
    second_refresh = rotated.json()["refresh_token"]
    assert second_refresh != first_refresh

    # 宽限期内重复使用旧令牌（多标签页并发）只拒绝该请求，不牵连新令牌
    reused = await client.post(
        "/api/auth/refresh", json={"refresh_token": first_refresh}
    )
    assert reused.status_code == 401

    still_valid = await client.post(
        "/api/auth/refresh", json={"refresh_token": second_refresh}
    )
    assert still_valid.status_code == 200


@pytest.mark.asyncio
async def test_refresh_reuse_after_grace_revokes_all(client, db_session_maker):
    await _create_user(db_session_maker)
    login_response = await _login(client)
    first_refresh = login_response.json()["refresh_token"]

    rotated = await client.post(
        "/api/auth/refresh", json={"refresh_token": first_refresh}
    )
    second_refresh = rotated.json()["refresh_token"]

    # 把旧令牌的吊销时间改到宽限期之外，模拟真正的令牌泄露重放
    async with db_session_maker() as session:
        row = (
            await session.execute(
                select(RefreshToken).where(
                    RefreshToken.token_hash == hash_refresh_token(first_refresh)
                )
            )
        ).scalar_one()
        row.revoked_at = datetime.utcnow() - timedelta(minutes=5)
        await session.commit()

    reused = await client.post(
        "/api/auth/refresh", json={"refresh_token": first_refresh}
    )
    assert reused.status_code == 401

    after_reuse = await client.post(
        "/api/auth/refresh", json={"refresh_token": second_refresh}
    )
    assert after_reuse.status_code == 401


@pytest.mark.asyncio
async def test_logout_revokes_refresh_token(client, db_session_maker):
    await _create_user(db_session_maker)
    login_response = await _login(client)
    refresh_token = login_response.json()["refresh_token"]

    logout_response = await client.post(
        "/api/auth/logout", json={"refresh_token": refresh_token}
    )
    assert logout_response.status_code == 200

    refreshed = await client.post(
        "/api/auth/refresh", json={"refresh_token": refresh_token}
    )
    assert refreshed.status_code == 401


# ── 路由鉴权 ─────────────────────────────────────────────────

@pytest.mark.asyncio
@pytest.mark.parametrize(
    "path",
    ["/api/customers", "/api/products", "/api/projects", "/api/dashboard"],
)
async def test_previously_public_routes_require_token(client, path):
    response = await client.get(path)

    assert response.status_code == 401


@pytest.mark.asyncio
async def test_customers_requires_menu_permission(client, db_session_maker):
    user_id = await _create_user(db_session_maker, permissions=[])
    token = create_access_token({"sub": user_id, "username": "alice"})

    response = await client.get("/api/customers", headers=_bearer(token))

    assert response.status_code == 403


@pytest.mark.asyncio
async def test_customers_allows_user_with_permission(client, db_session_maker):
    user_id = await _create_user(db_session_maker, permissions=["customers"])
    token = create_access_token({"sub": user_id, "username": "alice"})

    response = await client.get("/api/customers", headers=_bearer(token))

    assert response.status_code == 200


@pytest.mark.asyncio
async def test_projects_user_can_read_customers_for_project_form(
    client, db_session_maker
):
    # 项目页面的客户下拉框需要读取客户列表
    user_id = await _create_user(db_session_maker, permissions=["projects"])
    token = create_access_token({"sub": user_id, "username": "alice"})

    response = await client.get("/api/customers", headers=_bearer(token))

    assert response.status_code == 200


@pytest.mark.asyncio
async def test_public_registration_is_removed(client):
    response = await client.post(
        "/api/auth/register",
        json={"username": "newuser", "password": "secret123"},
    )

    assert response.status_code == 404


@pytest.mark.asyncio
async def test_contract_mutations_require_token(client):
    assert (await client.get("/api/contracts/does-not-exist")).status_code == 401
    assert (await client.post("/api/contracts", json={})).status_code == 401
    assert (
        await client.delete("/api/contracts/does-not-exist")
    ).status_code == 401


@pytest.mark.asyncio
async def test_contract_ai_import_requires_permission(client, db_session_maker):
    assert (
        await client.post("/api/contracts/ai-import/preview", json={})
    ).status_code == 401

    user_id = await _create_user(
        db_session_maker, username="dash2", permissions=["dashboard"]
    )
    token = create_access_token({"sub": user_id, "username": "dash2"})

    for path in (
        "/api/contracts/ai-import/preview",
        "/api/contracts/ai-import/confirm",
    ):
        response = await client.post(path, json={}, headers=_bearer(token))
        assert response.status_code == 403


def test_contract_upload_rejects_path_traversal_file_id():
    with pytest.raises(HTTPException) as exc_info:
        _resolve_contract_upload("../../invoices/some-file")

    assert exc_info.value.status_code == 400


@pytest.mark.asyncio
async def test_certificates_require_menu_permission(client, db_session_maker):
    user_id = await _create_user(db_session_maker, permissions=[])
    token = create_access_token({"sub": user_id, "username": "alice"})
    assert (
        await client.get("/api/certificates", headers=_bearer(token))
    ).status_code == 403

    cert_user_id = await _create_user(
        db_session_maker, username="certuser", permissions=["certificates"]
    )
    cert_token = create_access_token(
        {"sub": cert_user_id, "username": "certuser"}
    )
    assert (
        await client.get("/api/certificates", headers=_bearer(cert_token))
    ).status_code == 200


@pytest.mark.asyncio
async def test_ai_config_requires_admin(client, db_session_maker):
    user_id = await _create_user(db_session_maker)
    token = create_access_token({"sub": user_id, "username": "alice"})

    response = await client.post(
        "/api/document/ai-service/config",
        json={"service_type": "openai_compatible"},
        headers=_bearer(token),
    )

    assert response.status_code == 403


@pytest.mark.asyncio
async def test_dashboard_user_can_read_project_funnel_only(
    client, db_session_maker
):
    user_id = await _create_user(
        db_session_maker, username="dash", permissions=["dashboard"]
    )
    token = create_access_token({"sub": user_id, "username": "dash"})

    funnel = await client.get(
        "/api/projects/stats/funnel", headers=_bearer(token)
    )
    projects = await client.get("/api/projects", headers=_bearer(token))

    assert funnel.status_code == 200
    assert projects.status_code == 403


@pytest.mark.asyncio
async def test_password_change_invalidates_old_access_token(
    client, db_session_maker
):
    user_id = await _create_user(db_session_maker)
    token = create_access_token({"sub": user_id, "username": "alice"})

    changed = await client.post(
        "/api/users/change-password",
        params={"old_password": PASSWORD, "new_password": "newsecret123"},
        headers=_bearer(token),
    )
    assert changed.status_code == 200

    me = await client.get("/api/auth/me", headers=_bearer(token))
    assert me.status_code == 401


# ── 审计日志 ─────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_write_request_creates_audit_log(client, db_session_maker):
    user_id = await _create_user(
        db_session_maker, username="admin", role="admin", permissions=["customers"]
    )
    token = create_access_token(
        {"sub": user_id, "username": "admin"}, timedelta(minutes=5)
    )

    response = await client.post(
        "/api/customers",
        json={"name": "审计测试客户"},
        headers=_bearer(token),
    )
    assert response.status_code == 200

    async with db_session_maker() as session:
        rows = (await session.execute(select(AuditLog))).scalars().all()

    assert any(
        row.method == "POST"
        and row.path == "/api/customers"
        and row.user_id == user_id
        and row.status_code == 200
        for row in rows
    )


# ── 登录限流 / Webhook 默认拒绝 ───────────────────────────────

@pytest.mark.asyncio
async def test_login_is_rate_limited(client):
    for _ in range(settings.LOGIN_MAX_ATTEMPTS):
        response = await _login(client, "nobody", "wrong-password")
        assert response.status_code == 401

    blocked = await _login(client, "nobody", "wrong-password")
    assert blocked.status_code == 429


@pytest.mark.asyncio
async def test_login_rate_limit_ignores_spoofed_forwarded_for(client):
    for index in range(settings.LOGIN_MAX_ATTEMPTS):
        response = await client.post(
            "/api/auth/login",
            json={"username": "spoofed", "password": "wrong-password"},
            headers={"X-Forwarded-For": f"10.0.0.{index}"},
        )
        assert response.status_code == 401

    blocked = await client.post(
        "/api/auth/login",
        json={"username": "spoofed", "password": "wrong-password"},
        headers={"X-Forwarded-For": "10.0.0.99"},
    )
    assert blocked.status_code == 429


@pytest.mark.asyncio
async def test_login_rate_limit_is_global_per_ip(client):
    for index in range(settings.LOGIN_MAX_ATTEMPTS_PER_IP):
        response = await _login(client, f"nobody{index}", "wrong-password")
        assert response.status_code == 401

    blocked = await _login(client, "another-user", "wrong-password")
    assert blocked.status_code == 429


@pytest.mark.asyncio
async def test_webhook_is_disabled_without_api_key(client):
    response = await client.post(
        "/api/webhooks/contract",
        json={"data": {"customer_name": "某客户"}},
    )

    assert response.status_code == 503
