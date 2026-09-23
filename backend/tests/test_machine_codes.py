import json

from app.services.machine_codes import (
    normalize_machine_codes,
    parse_machine_codes,
    dump_machine_codes,
)


def test_normalize_strips_and_drops_blanks():
    assert normalize_machine_codes(["  ABC123 ", "", "   ", "DEF"]) == ["ABC123", "DEF"]


def test_normalize_dedupes_case_insensitively_keeping_first_spelling():
    assert normalize_machine_codes(["abc", "ABC", "AbC", "def"]) == ["abc", "def"]


def test_normalize_preserves_input_order():
    # 其余顺序断言都恰好用了已排序的输入，一个 sorted() 回归不会被发现
    assert normalize_machine_codes(["b", "a"]) == ["b", "a"]
    assert normalize_machine_codes(["z", "a", "m"]) == ["z", "a", "m"]


def test_normalize_tolerates_none_and_non_list():
    assert normalize_machine_codes(None) == []
    assert normalize_machine_codes("abc") == []
    assert normalize_machine_codes([]) == []


def test_normalize_coerces_non_string_entries():
    assert normalize_machine_codes([123, "abc"]) == ["123", "abc"]


def test_parse_reads_json_array():
    assert parse_machine_codes('["ABC", "def"]') == ["ABC", "def"]


def test_parse_normalizes_what_it_reads():
    assert parse_machine_codes('["abc", "ABC", ""]') == ["abc"]


def test_parse_degrades_safely_on_bad_input():
    assert parse_machine_codes(None) == []
    assert parse_machine_codes("") == []
    assert parse_machine_codes("not json") == []
    assert parse_machine_codes('{"a": 1}') == []


def test_dump_serializes_normalized_list():
    assert json.loads(dump_machine_codes([" abc ", "ABC", "def"])) == ["abc", "def"]


def test_dump_returns_none_when_empty():
    assert dump_machine_codes([]) is None
    assert dump_machine_codes(["  "]) is None
    assert dump_machine_codes(None) is None
