import datetime
from types import SimpleNamespace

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
