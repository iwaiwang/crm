import datetime
import json

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.api.certificates import _parse_product_mapping, get_certificate_products
from app.database import Base
from app.models import Certificate, Customer, Setting, User
from app.schemas.setting import SettingKeys


def test_parses_new_object_format():
    raw = json.dumps([{"name": "无纸化病案归档", "code": "ofdconvert-standalone"}])

    assert _parse_product_mapping(raw) == {"无纸化病案归档": "ofdconvert-standalone"}


def test_parses_legacy_string_format_without_code():
    raw = json.dumps(["无纸化病案归档"])

    assert _parse_product_mapping(raw) == {"无纸化病案归档": None}


def test_tolerates_malformed_json():
    assert _parse_product_mapping("not json") == {}
    assert _parse_product_mapping(None) == {}


def test_skips_blank_names():
    raw = json.dumps([{"name": "  ", "code": "x"}, {"name": "A", "code": ""}])

    assert _parse_product_mapping(raw) == {"A": None}


async def _seed_and_query(product_code: str, settings_value: str):
    """建库、写入一条证书与设置项，然后直接调用端点函数。

    返回 {name: code} 形式的接口结果。
    """
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)

    session_factory = async_sessionmaker(engine, expire_on_commit=False)

    async with session_factory() as session:
        admin = User(
            username="products-admin",
            email="products-admin@example.com",
            password_hash="not-used",
            role="admin",
            is_active=True,
        )
        customer = Customer(name="测试医院")
        session.add_all([admin, customer])
        await session.flush()
        session.add(
            Certificate(
                customer_id=customer.id,
                customer_name="测试医院",
                product_name="病案系统",
                product_code=product_code,
                start_date=datetime.date(2026, 1, 1),
                end_date=datetime.date(2027, 1, 1),
                is_permanent=False,
                status="active",
                applicant_id=admin.id,
            )
        )
        session.add(
            Setting(
                key=SettingKeys.CERT_PRODUCT_NAMES,
                value=settings_value,
                value_type="json",
            )
        )
        await session.commit()

        products = await get_certificate_products(session, admin)

    await engine.dispose()
    return {product.name: product.code for product in products}


@pytest.mark.asyncio
async def test_certificate_only_name_has_no_code():
    """只出现在证书行上的名称不贡献代码：证书行是历史快照，代码只以设置项为权威。"""
    settings_value = json.dumps([{"name": "已配置产品", "code": "ofdconvert-standalone"}])

    result = await _seed_and_query(
        product_code="ofdconvert-standalone", settings_value=settings_value
    )

    assert result["病案系统"] is None
    assert result["已配置产品"] == "ofdconvert-standalone"


@pytest.mark.asyncio
async def test_settings_code_wins_over_certificate_row_code():
    """同名出现在证书行与设置项时，采用设置项的代码，且结果与行顺序无关。"""
    settings_value = json.dumps([{"name": "病案系统", "code": "ofdconvert-hospital"}])

    result = await _seed_and_query(
        product_code="stale-historical-code", settings_value=settings_value
    )

    assert result["病案系统"] == "ofdconvert-hospital"

