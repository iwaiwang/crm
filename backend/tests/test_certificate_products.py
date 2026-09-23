import json

from app.api.certificates import _parse_product_mapping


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
