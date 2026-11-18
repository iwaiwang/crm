"""API test fixtures for security-hardening tests."""
import os

# Must be set before app.config is imported.
os.environ["SECRET_KEY"] = "test-secret-" + "a" * 48
os.environ["DEBUG"] = "false"
os.environ["ACCESS_TOKEN_EXPIRE_MINUTES"] = "120"
os.environ["LOGIN_MAX_ATTEMPTS"] = "5"
os.environ["LOGIN_MAX_ATTEMPTS_PER_IP"] = "50"
os.environ["LOGIN_WINDOW_SECONDS"] = "900"
os.environ["REFRESH_REUSE_GRACE_SECONDS"] = "60"
os.environ["TRUST_PROXY_HEADERS"] = "false"
os.environ["WEBHOOK_API_KEY"] = ""

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from app.database import Base, get_db
from app.main import app
from app.utils.rate_limit import reset_rate_limits


@pytest_asyncio.fixture
async def db_session_maker():
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        poolclass=StaticPool,
        connect_args={"check_same_thread": False},
    )
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    maker = async_sessionmaker(engine, expire_on_commit=False)
    yield maker
    await engine.dispose()


@pytest_asyncio.fixture
async def client(db_session_maker, monkeypatch):
    import app.middleware.audit as audit_module

    async def override_get_db():
        async with db_session_maker() as session:
            try:
                yield session
                await session.commit()
            except Exception:
                await session.rollback()
                raise

    app.dependency_overrides[get_db] = override_get_db
    monkeypatch.setattr(audit_module, "async_session_maker", db_session_maker)
    reset_rate_limits()

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as test_client:
        yield test_client

    app.dependency_overrides.clear()
    reset_rate_limits()
