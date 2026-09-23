"""服务器机器码的规范化与 JSON 读写。

机器码以 JSON 数组文本存于 TEXT 列。下游对机器码只做**忽略大小写**的字符串比对
（任一命中即通过），因此这里也按忽略大小写去重，并保留首次出现的原始写法，
避免同一台机器因大小写不同被当成两条。

列类型是 TEXT 而非 SQLAlchemy 的 JSON：`auto_migrate_columns` 的 `_get_sqlite_type`
不识别 JSON 类型，会自动建表时退化成 VARCHAR(255)，放不下列表。
"""
import json


def normalize_machine_codes(values) -> list[str]:
    """strip、丢弃空项、按忽略大小写去重（保留首次出现的写法）。"""
    if not isinstance(values, (list, tuple)):
        return []
    result: list[str] = []
    seen: set[str] = set()
    for entry in values:
        if entry is None:
            continue
        text = str(entry).strip()
        if not text:
            continue
        key = text.lower()
        if key in seen:
            continue
        seen.add(key)
        result.append(text)
    return result


def parse_machine_codes(raw) -> list[str]:
    """JSON 数组文本 → 规范化列表。None、空串、坏 JSON、非数组一律返回 []。"""
    if not raw:
        return []
    try:
        decoded = json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return []
    return normalize_machine_codes(decoded)


def dump_machine_codes(values) -> str | None:
    """规范化后序列化为 JSON 文本；结果为空时返回 None（库里存 NULL）。"""
    normalized = normalize_machine_codes(values)
    if not normalized:
        return None
    return json.dumps(normalized, ensure_ascii=False)
