import datetime

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.orm import selectinload

from app.api.customers import (
    _build_customer_response,
    create_customer,
    update_customer,
)
from app.database import Base
from app.models import Certificate, Customer, User
from app.schemas.customer import CustomerCreate, CustomerUpdate


@pytest.mark.asyncio
async def test_certificate_persists_binding_fields():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)

    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    async with session_factory() as session:
        admin = User(
            username="mb-admin",
            email="mb-admin@example.com",
            password_hash="x",
            role="admin",
            is_active=True,
        )
        session.add(admin)
        await session.flush()

        cert = Certificate(
            customer_name="测试医院",
            product_name="无纸化病案归档",
            product_code="ofdconvert-standalone",
            machine_binding="strict",
            machine_codes='["ABC123"]',
            start_date=datetime.date(2026, 9, 23),
            end_date=datetime.date(2027, 9, 23),
            status="pending",
            applicant_id=admin.id,
        )
        session.add(cert)
        await session.commit()

        stored = (
            await session.execute(select(Certificate).where(Certificate.id == cert.id))
        ).scalar_one()
        assert stored.machine_binding == "strict"
        assert stored.machine_codes == '["ABC123"]'

    await engine.dispose()


@pytest.mark.asyncio
async def test_customer_persists_machine_codes_as_json_text():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)

    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    async with session_factory() as session:
        customer = Customer(name="测试医院", machine_codes='["ABC123"]')
        session.add(customer)
        await session.commit()

        stored = (
            await session.execute(select(Customer).where(Customer.id == customer.id))
        ).scalar_one()
        assert stored.machine_codes == '["ABC123"]'

    await engine.dispose()


@pytest.mark.asyncio
async def test_create_customer_round_trips_machine_codes_as_list():
    """真实写路径：create_customer 落库为 JSON 文本，响应层再解析回字符串列表。

    覆盖 create_customer 的 exclude/dump_machine_codes 与
    CustomerResponse._parse_machine_codes —— 二者任一损坏都会让 API 返回错误形状。
    """
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)

    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    async with session_factory() as session:
        created = await create_customer(
            CustomerCreate(name="测试医院", machine_codes=["ABC123", "abc123", "  "]),
            session,
        )
        # 去重忽略大小写、丢空项
        assert created.machine_codes == ["ABC123"]
        assert all(isinstance(code, str) for code in created.machine_codes)

        stored = (
            await session.execute(
                select(Customer)
                .options(selectinload(Customer.contacts))
                .where(Customer.id == created.id)
            )
        ).scalar_one()
        # 库里存 JSON 文本
        assert stored.machine_codes == '["ABC123"]'
        # 响应层必须解析回真正的列表，而不是把 JSON 串原样返回
        response = await _build_customer_response(stored)
        assert isinstance(response.machine_codes, list)
        assert response.machine_codes == ["ABC123"]

    await engine.dispose()


@pytest.mark.asyncio
async def test_update_customer_with_empty_list_clears_machine_codes():
    """空列表是「清空机器码」的有效意图，dump 后存 NULL。"""
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)

    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    async with session_factory() as session:
        created = await create_customer(
            CustomerCreate(name="测试医院", machine_codes=["ABC123"]), session
        )

        updated = await update_customer(created.id, CustomerUpdate(machine_codes=[]), session)

        assert updated.machine_codes == []
        stored = (
            await session.execute(select(Customer).where(Customer.id == created.id))
        ).scalar_one()
        assert stored.machine_codes is None

    await engine.dispose()


@pytest.mark.asyncio
async def test_update_customer_omitting_machine_codes_leaves_them_untouched():
    """未提供 machine_codes 时不得覆盖已存的机器码。"""
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)

    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    async with session_factory() as session:
        created = await create_customer(
            CustomerCreate(name="测试医院", machine_codes=["ABC123"]), session
        )

        updated = await update_customer(created.id, CustomerUpdate(name="改名医院"), session)

        assert updated.machine_codes == ["ABC123"]
        stored = (
            await session.execute(select(Customer).where(Customer.id == created.id))
        ).scalar_one()
        assert stored.name == "改名医院"
        assert stored.machine_codes == '["ABC123"]'

    await engine.dispose()
