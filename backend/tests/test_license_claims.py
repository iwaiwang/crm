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
        machine_binding=None,
        machine_codes=None,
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


def test_unbound_certificate_omits_binding_keys_entirely():
    claims = build_license_claims(_cert(), _key(), ISSUED_AT)

    assert "machineBinding" not in claims
    assert "machineCodes" not in claims


def test_explicit_none_binding_also_omits_keys():
    claims = build_license_claims(_cert(machine_binding="none"), _key(), ISSUED_AT)

    assert "machineBinding" not in claims
    assert "machineCodes" not in claims


def test_strict_binding_emits_binding_and_codes():
    claims = build_license_claims(
        _cert(machine_binding="strict", machine_codes='["ABC123", "def456"]'),
        _key(),
        ISSUED_AT,
    )

    assert claims["machineBinding"] == "strict"
    assert claims["machineCodes"] == ["ABC123", "def456"]


def test_strict_binding_normalizes_codes():
    claims = build_license_claims(
        _cert(machine_binding="strict", machine_codes='[" abc ", "ABC", "def"]'),
        _key(),
        ISSUED_AT,
    )

    assert claims["machineCodes"] == ["abc", "def"]


def test_strict_binding_without_codes_is_rejected():
    with pytest.raises(ValueError, match="机器码"):
        build_license_claims(_cert(machine_binding="strict", machine_codes=None), _key(), ISSUED_AT)


def test_strict_binding_with_only_blank_codes_is_rejected():
    with pytest.raises(ValueError, match="机器码"):
        build_license_claims(
            _cert(machine_binding="strict", machine_codes='["  ", ""]'), _key(), ISSUED_AT
        )


def test_unknown_binding_value_is_rejected():
    with pytest.raises(ValueError, match="绑定方式"):
        build_license_claims(_cert(machine_binding="loose"), _key(), ISSUED_AT)


def test_binding_value_is_case_and_space_insensitive():
    claims = build_license_claims(
        _cert(machine_binding="  STRICT  ", machine_codes='["A"]'), _key(), ISSUED_AT
    )

    assert claims["machineBinding"] == "strict"


def test_certificate_without_binding_attributes_is_tolerated():
    """回填脚本与测试会用不含这两个属性的对象；缺属性必须等同「不绑定」，不得抛错。"""
    bare = SimpleNamespace(
        id="cert-bare",
        customer_id=None,
        customer_name="测试医院",
        product_code="ofdconvert-standalone",
        start_date=datetime.date(2026, 1, 1),
        end_date=datetime.date(2027, 1, 1),
        is_permanent=False,
    )

    claims = build_license_claims(bare, _key(), ISSUED_AT)

    assert "machineBinding" not in claims
    assert "machineCodes" not in claims
