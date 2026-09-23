import datetime
from types import SimpleNamespace

import pytest

from app.scripts import reissue_licenses
from app.scripts.reissue_licenses import LICENSE_VERSION_TARGET, needs_reissue


def _cert(**overrides):
    base = dict(status="active", license_version=2, product_code="ofdconvert-standalone")
    base.update(overrides)
    return SimpleNamespace(**base)


def test_targets_active_v2_certificates():
    assert LICENSE_VERSION_TARGET == 3
    assert needs_reissue(_cert()) is True


def test_skips_already_migrated():
    assert needs_reissue(_cert(license_version=3)) is False


def test_skips_non_active():
    assert needs_reissue(_cert(status="revoked")) is False
    assert needs_reissue(_cert(status="pending")) is False


def test_skips_when_product_code_missing():
    assert needs_reissue(_cert(product_code=None)) is False


def test_skips_legacy_without_license_file():
    assert needs_reissue(_cert(license_version=None)) is False


class _FakeResult:
    """`_run` 只用两种取数方式：取签发密钥、取证书集合。"""

    def __init__(self, key):
        self._key = key

    def scalar_one_or_none(self):
        return self._key

    def scalars(self):
        return self

    def all(self):
        return []


class _FakeSession:
    def __init__(self, key):
        self._key = key

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc_info):
        return False

    async def execute(self, _statement):
        return _FakeResult(self._key)

    async def commit(self):
        pass

    async def rollback(self):
        pass


def _patch_run(monkeypatch, calls):
    """记录 init_db 是否被调用；会话工厂替换为不碰数据库的假实现。"""

    async def _recording_init_db():
        calls.append("init_db")

    monkeypatch.setattr(reissue_licenses, "init_db", _recording_init_db)
    monkeypatch.setattr(
        reissue_licenses,
        "async_session_maker",
        lambda: _FakeSession(key=SimpleNamespace(fingerprint="SHA256:TEST")),
    )


@pytest.mark.asyncio
async def test_dry_run_does_not_touch_schema(monkeypatch):
    """`--dry-run` 不得调用 init_db()。

    init_db() 会经 auto_migrate_columns() 用裸 sqlite3 在硬编码路径上 ALTER TABLE 并自行
    commit，绕过 session，rollback() 撤不掉——那样 dry-run 会在操作员批准前改写表结构。
    """
    calls = []
    _patch_run(monkeypatch, calls)

    assert await reissue_licenses._run(apply=False) == 0
    assert calls == []


@pytest.mark.asyncio
async def test_apply_runs_migrations(monkeypatch):
    calls = []
    _patch_run(monkeypatch, calls)

    assert await reissue_licenses._run(apply=True) == 0
    assert calls == ["init_db"]
