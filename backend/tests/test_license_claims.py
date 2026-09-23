import datetime
from types import SimpleNamespace

import pytest

from app.services.license_claims import build_license_claims


def _cert(**overrides):
    base = dict(
        id="9f403965-e047-47a5-94e6-395f7fe0376b",
        customer_id="c-1",
        customer_name="宜宾第一人民医院",
        product_code="ofdconvert-standalone",
        start_date=datetime.date(2026, 9, 23),
        end_date=datetime.date(2027, 9, 23),
        is_permanent=False,
    )
    base.update(overrides)
    return SimpleNamespace(**base)


def _key():
    return SimpleNamespace(fingerprint="SHA256:2E:65:E0:E0")


ISSUED_AT = datetime.datetime(2026, 9, 23, 8, 8, 21, 707798, tzinfo=datetime.timezone.utc)


def test_maps_crm_fields_to_license_claims():
    claims = build_license_claims(_cert(), _key(), ISSUED_AT)

    assert set(claims) == {
        "licenseId",
        "customerId",
        "customerName",
        "product",
        "issuedAt",
        "notBefore",
        "expiresAt",
        "keyId",
        "maxConcurrency",
    }
    assert claims["licenseId"] == "9f403965-e047-47a5-94e6-395f7fe0376b"
    assert claims["customerId"] == "c-1"
    assert claims["customerName"] == "宜宾第一人民医院"
    assert claims["product"] == "ofdconvert-standalone"
    assert claims["keyId"] == "SHA256:2E:65:E0:E0"
    assert claims["maxConcurrency"] == 1


def test_dates_use_utc_day_boundaries():
    claims = build_license_claims(_cert(), _key(), ISSUED_AT)

    assert claims["notBefore"] == "2026-09-23T00:00:00Z"
    assert claims["expiresAt"] == "2027-09-23T23:59:59.999999Z"
    assert claims["issuedAt"] == "2026-09-23T08:08:21.707798Z"


def test_permanent_certificate_omits_expires_at():
    claims = build_license_claims(_cert(is_permanent=True), _key(), ISSUED_AT)

    assert "expiresAt" not in claims


def test_omits_null_customer_id():
    claims = build_license_claims(_cert(customer_id=None), _key(), ISSUED_AT)

    assert "customerId" not in claims


def test_rejects_missing_product_code():
    with pytest.raises(ValueError, match="产品代码"):
        build_license_claims(_cert(product_code=None), _key(), ISSUED_AT)


def test_serializes_to_expected_json_shape():
    import json

    claims = build_license_claims(_cert(), _key(), ISSUED_AT)
    raw = json.dumps(claims, ensure_ascii=False, sort_keys=True, separators=(",", ":"))

    assert '"product":"ofdconvert-standalone"' in raw
    assert "无纸化" not in raw  # 确认没有混入旧键
    assert "key_fingerprint" not in raw
    assert "is_permanent" not in raw
