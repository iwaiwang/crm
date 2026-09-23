import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.database import Base
from app.models import Certificate, Customer, User


@pytest.mark.asyncio
async def test_certificate_persists_product_code():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)

    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    async with session_factory() as session:
        admin = User(
            username="pc-admin",
            email="pc-admin@example.com",
            password_hash="x",
            role="admin",
            is_active=True,
        )
        session.add(admin)
        await session.flush()
        cert = Certificate(
            customer_name="宜宾第一人民医院",
            product_name="无纸化病案归档",
            product_code="ofdconvert-standalone",
            start_date=__import__("datetime").date(2026, 9, 23),
            end_date=__import__("datetime").date(2027, 9, 23),
            status="pending",
            applicant_id=admin.id,
        )
        session.add(cert)
        await session.commit()

        stored = (
            await session.execute(select(Certificate).where(Certificate.id == cert.id))
        ).scalar_one()
        assert stored.product_code == "ofdconvert-standalone"

    await engine.dispose()
