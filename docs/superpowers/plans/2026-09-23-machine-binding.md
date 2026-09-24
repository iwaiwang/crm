# 证书机器绑定 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 让证书可绑定服务器机器码——申请时可选「严格绑定」，机器码随客户维护、申请时带出，签发的 `license.lic` 携带下游认可的 `machineBinding` / `machineCodes`。

**Architecture:** 机器码作为客户属性维护，作为申请时的**默认值**；证书**快照**自己的绑定方式与机器码，`build_license_claims` 继续只读证书、不依赖关系加载。规范化（strip/丢空/忽略大小写去重/JSON 读写）收敛到一个独立小模块，供客户 API 与载荷映射共用。

**Tech Stack:** Python 3.14 / FastAPI / SQLAlchemy 2.0 (AsyncSession) / pytest；Vue 3 + Element Plus；验收侧 JDK 25 + `ofdconvert-license-core`。

**Spec:** `docs/superpowers/specs/2026-09-23-machine-binding-design.md`

## Global Constraints

- `machineBinding` 只允许两个取值：**缺省/空/NULL/`none`（不绑定）** 或 **`strict`（严格绑定）**。任何其它非空取值下游判 `MALFORMED`——**绝不透传用户输入的任意字符串**。
- `strict` 时 `machineCodes` **必须非空**，否则下游判 `MALFORMED`。
- 机器码比对**忽略大小写**，列表内**任一命中即通过**。
- 不绑定时载荷中**两个键都不出现**（不是 `null`）——对齐 `LicenseClaims` 的 `@JsonInclude(NON_NULL)`。
- 「不绑定」在库中存 `NULL`，不存 `'none'`。
- 机器码去重按**忽略大小写**比较，保留首次出现的原始写法；空项丢弃；入库前逐项 `strip()`。
- JSON 以 `TEXT` 列存储（不用 `Column(JSON)`：`auto_migrate_columns` 的 `_get_sqlite_type` 不认 JSON，会退化成 `VARCHAR(255)`）。
- 测试命令一律在 `backend/` 下执行：`./venv/bin/python -m pytest tests/ -v`。

---

### Task 1: 机器码规范化工具模块

**Files:**
- Create: `backend/app/services/machine_codes.py`
- Test: `backend/tests/test_machine_codes.py`

**Interfaces:**
- Consumes: 无
- Produces:
  - `normalize_machine_codes(values) -> list[str]`
  - `parse_machine_codes(raw: str | None) -> list[str]`
  - `dump_machine_codes(values) -> str | None`

- [ ] **Step 1: 写失败测试**

创建 `backend/tests/test_machine_codes.py`：

```python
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
```

- [ ] **Step 2: 运行测试确认失败**

Run: `./venv/bin/python -m pytest tests/test_machine_codes.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'app.services.machine_codes'`

- [ ] **Step 3: 实现**

创建 `backend/app/services/machine_codes.py`：

```python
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
```

- [ ] **Step 4: 运行测试确认通过**

Run: `./venv/bin/python -m pytest tests/test_machine_codes.py -v`
Expected: 9 passed

- [ ] **Step 5: 提交**

```bash
git add backend/app/services/machine_codes.py backend/tests/test_machine_codes.py
git commit -m "feat: add machine code normalization helpers"
```

---

### Task 2: 载荷映射输出机器绑定

**Files:**
- Modify: `backend/app/services/license_claims.py`
- Test: `backend/tests/test_license_claims.py`

**Interfaces:**
- Consumes: `parse_machine_codes(raw)`（Task 1）
- Produces:
  - `MACHINE_BINDING_STRICT = "strict"`
  - `build_license_claims` 在证书为严格绑定时额外输出 `machineBinding` 与 `machineCodes`

- [ ] **Step 1: 写失败测试**

在 `backend/tests/test_license_claims.py` 末尾追加：

```python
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
```

同时更新该文件顶部的 `_cert` 工厂，让它带上这两个字段（保持既有断言不受影响）：

```python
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
```

- [ ] **Step 2: 运行测试确认失败**

Run: `./venv/bin/python -m pytest tests/test_license_claims.py -v`
Expected: FAIL — 新增用例因 `machineBinding` 缺失而失败

- [ ] **Step 3: 实现**

在 `backend/app/services/license_claims.py` 的 import 区追加：

```python
from app.services.machine_codes import parse_machine_codes
```

在 `MAX_CONCURRENCY = 1` 附近新增常量：

```python
MACHINE_BINDING_STRICT = "strict"
```

新增私有函数（放在 `build_license_claims` 之前）：

```python
def _binding_of(cert) -> str | None:
    """把证书上的绑定方式规范为 'strict' 或 None（不绑定）。

    库里只应出现 NULL 或 'strict'。这里额外把 'none'/空串归入不绑定，
    是为容忍手工改库或历史数据；写入侧不接受这两个写法，见 spec §4.2。
    """
    raw = (getattr(cert, "machine_binding", None) or "").strip().lower()
    if not raw or raw == "none":
        return None
    if raw != MACHINE_BINDING_STRICT:
        raise ValueError(f"未知的绑定方式: {raw}")
    return MACHINE_BINDING_STRICT
```

在 `build_license_claims` 中、`unknown = set(claims) - ALLOWED_CLAIM_KEYS` **之前**插入：

```python
    binding = _binding_of(cert)
    if binding:
        codes = parse_machine_codes(getattr(cert, "machine_codes", None))
        if not codes:
            raise ValueError("绑定方式为严格绑定，但未提供机器码")
        claims["machineBinding"] = binding
        claims["machineCodes"] = codes
```

- [ ] **Step 4: 运行测试确认通过**

Run: `./venv/bin/python -m pytest tests/test_license_claims.py -v`
Expected: 全部 PASS（既有 6 条 + 新增 9 条 = 15 条）

- [ ] **Step 5: 提交**

```bash
git add backend/app/services/license_claims.py backend/tests/test_license_claims.py
git commit -m "feat: emit machine binding in license claims"
```

---

### Task 3: 数据层——客户与证书新增绑定字段

**Files:**
- Modify: `backend/app/models/customer.py:32`
- Modify: `backend/app/models/certificate.py:17`
- Modify: `backend/app/schemas/customer.py`
- Modify: `backend/app/schemas/certificate.py`
- Modify: `backend/app/api/customers.py`（create 与 update 两处写库）
- Test: `backend/tests/test_machine_binding_model.py`

**Interfaces:**
- Consumes: `dump_machine_codes` / `parse_machine_codes`（Task 1）
- Produces:
  - `Customer.machine_codes: Column(Text, nullable=True)` — JSON 数组文本
  - `Certificate.machine_binding: Column(String(20), nullable=True)`
  - `Certificate.machine_codes: Column(Text, nullable=True)`
  - `CertificateCreate.machine_binding: Optional[str]`、`CertificateCreate.machine_codes: List[str]`
  - `CustomerBase.machine_codes: List[str]`、`CustomerUpdate.machine_codes: Optional[List[str]]`

- [ ] **Step 1: 写失败测试**

创建 `backend/tests/test_machine_binding_model.py`：

```python
import datetime

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.database import Base
from app.models import Certificate, Customer, User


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
```

- [ ] **Step 2: 运行测试确认失败**

Run: `./venv/bin/python -m pytest tests/test_machine_binding_model.py -v`
Expected: FAIL — `TypeError: 'machine_binding' is an invalid keyword argument for Certificate`

- [ ] **Step 3: 实现**

`backend/app/models/customer.py`，在 `remark` 之后、`created_at` 之前插入：

```python
    machine_codes = Column(Text, nullable=True, comment="服务器机器码 JSON 数组，申请证书时预填")
```

`backend/app/models/certificate.py`，在 `product_code` 之后插入：

```python
    machine_binding = Column(String(20), nullable=True, comment="机器绑定方式：NULL=不绑定，strict=严格绑定")
    machine_codes = Column(Text, nullable=True, comment="签发时快照的机器码 JSON 数组")
```

`backend/app/schemas/customer.py`：

- `CustomerBase` 末尾追加：

```python
    machine_codes: List[str] = Field(default_factory=list, description="服务器机器码列表")
```

- `CustomerUpdate` 末尾追加：

```python
    machine_codes: Optional[List[str]] = None
```

- `CustomerResponse` 不做改动：它继承 `CustomerBase`，会带上 `machine_codes`，但 ORM 上该属性是
  JSON 文本而非列表，直接由 `from_attributes` 取值会类型不符。因此在 `CustomerResponse` 中显式覆盖并加转换器：

```python
class CustomerResponse(CustomerBase):
    id: str
    contacts: List[ContactResponse] = Field(default_factory=list, description="联系人列表")
    created_at: datetime
    updated_at: datetime

    @field_validator("machine_codes", mode="before")
    @classmethod
    def _parse_machine_codes(cls, value):
        from app.services.machine_codes import parse_machine_codes

        return parse_machine_codes(value) if isinstance(value, str) else (value or [])

    class Config:
        from_attributes = True
```

并在 `backend/app/schemas/customer.py` 顶部把导入改为：

```python
from pydantic import BaseModel, Field, field_validator
```

`backend/app/schemas/certificate.py`，`CertificateCreate` 的 `product_code` 之后追加：

```python
    machine_binding: Optional[str] = Field(None, max_length=20, description="绑定方式：None/none=不绑定，strict=严格绑定")
    machine_codes: List[str] = Field(default_factory=list, description="机器码列表，strict 时必填")
```

**`backend/app/api/customers.py`**：找到创建与更新客户的两处，写库时带上机器码。
先在该文件顶部导入区追加：

```python
from app.services.machine_codes import dump_machine_codes
```

创建客户处（构造 `Customer(...)` 的地方）追加一个关键字参数：

```python
        machine_codes=dump_machine_codes(data.machine_codes),
```

更新客户处（逐字段赋值的那段）追加：

```python
    if data.machine_codes is not None:
        customer.machine_codes = dump_machine_codes(data.machine_codes)
```

**注意**：`CustomerUpdate` 用 `Optional[List[str]] = None` 表示"未提供"，因此必须用
`is not None` 判断——传空数组 `[]` 是"清空机器码"的有效意图，会被 `dump_machine_codes`
转成 `None` 存库。

- [ ] **Step 4: 运行测试确认通过**

Run: `./venv/bin/python -m pytest tests/ -v`
Expected: 全部 PASS（含此前全部用例）

- [ ] **Step 5: 提交**

```bash
git add backend/app/models/customer.py backend/app/models/certificate.py backend/app/schemas/customer.py backend/app/schemas/certificate.py backend/app/api/customers.py backend/tests/test_machine_binding_model.py
git commit -m "feat: add machine binding fields to customers and certificates"
```

---

### Task 4: 重建迁移补齐新列

**Files:**
- Modify: `backend/app/database.py:118-175`（`_migrate_certificate_customer_optional`）
- Test: `backend/tests/test_migration_certificate_rebuild.py`

**Interfaces:**
- Consumes: 无
- Produces: 重建迁移的 `CREATE` / `INSERT` / `SELECT` 三处列清单都包含 `machine_binding` 与 `machine_codes`

**背景（务必理解再动手）：** 该函数把 `certificates` 重建为 `customer_id` 可空，
用的是**硬编码列清单**。`auto_migrate_columns()` 会**先**补缺失列、**后**调用它，
所以任何漏在清单里的新列都会被重建丢弃——上一轮 `product_code` 就栽在这里。

- [ ] **Step 1: 写失败测试**

在 `backend/tests/test_migration_certificate_rebuild.py` 末尾追加。该文件已有
`_LEGACY_CERTIFICATES_DDL`（旧表 DDL，含 `product_code`）、`_column_names(db_path)` 两个模块级
定义，这里复用它们并派生一份「已被通用迁移循环补齐机器绑定列」的 DDL：

```python
# 旧库结构 + 由通用迁移循环先行补齐的新列。
_LEGACY_WITH_BINDING_DDL = _LEGACY_CERTIFICATES_DDL.replace(
    "    product_code VARCHAR(50),\n",
    "    product_code VARCHAR(50),\n    machine_binding VARCHAR(20),\n    machine_codes TEXT,\n",
)


def test_rebuild_preserves_machine_binding_columns(tmp_path):
    db_path = str(tmp_path / "legacy_binding.db")
    conn = sqlite3.connect(db_path)
    try:
        conn.execute(_LEGACY_WITH_BINDING_DDL)
        conn.execute("CREATE TABLE customers (id VARCHAR(36) PRIMARY KEY, name VARCHAR(200))")
        conn.execute("INSERT INTO customers VALUES ('cust-1', '测试医院')")
        conn.execute(
            "INSERT INTO certificates "
            "(id, cert_serial, customer_id, customer_name, product_name, product_code, "
            " machine_binding, machine_codes, start_date, end_date, applicant_id) "
            "VALUES ('c2', 'SN2', 'cust-1', '测试医院', '产品A', 'pc-A', "
            " 'strict', '[\"ABC123\"]', '2024-01-01', '2025-01-01', 'u1')"
        )
        conn.commit()
    finally:
        conn.close()

    _migrate_certificate_customer_optional(db_path)

    columns = _column_names(db_path)
    assert "machine_binding" in columns
    assert "machine_codes" in columns

    conn = sqlite3.connect(db_path)
    try:
        row = conn.execute(
            "SELECT machine_binding, machine_codes FROM certificates WHERE id = 'c2'"
        ).fetchone()
    finally:
        conn.close()

    assert row == ("strict", '["ABC123"]')
```

- [ ] **Step 2: 运行测试确认失败**

Run: `./venv/bin/python -m pytest tests/test_migration_certificate_rebuild.py -v`
Expected: FAIL — 重建后 `machine_binding` 不在列清单中

- [ ] **Step 3: 实现**

在 `_migrate_certificate_customer_optional` 中，把 `machine_binding` 与 `machine_codes`
**同时**加入三处清单，位置保持一致（建议紧随 `product_code` 之后，即 `CREATE` 第 7、8 列）：

`CREATE TABLE certificates_new (...)` 列定义，在 `product_code VARCHAR(50),` 之后插入：

```sql
                machine_binding VARCHAR(20),
                machine_codes TEXT,
```

`INSERT INTO certificates_new (...)` 的列名清单，在 `product_code,` 之后插入：

```sql
                machine_binding, machine_codes,
```

`SELECT` 列表，在 `c.product_code,` 之后插入：

```sql
                c.machine_binding, c.machine_codes,
```

**注意：** `INSERT` 的列名清单与 `SELECT` 的表达式列表必须**逐列一一对应**，
数量与顺序都不能错位。改完请手工点数核对两侧（此前评审就是靠手工点数确认 25/25 一致的）。

- [ ] **Step 4: 运行测试确认通过**

Run: `./venv/bin/python -m pytest tests/ -v`
Expected: 全部 PASS

- [ ] **Step 5: 提交**

```bash
git add backend/app/database.py backend/tests/test_migration_certificate_rebuild.py
git commit -m "fix: keep machine binding columns in certificate table rebuild"
```

---

### Task 5: 签发与续期落库

**Files:**
- Modify: `backend/app/api/certificates.py:375`（create）、`:580`（renew）
- Test: `backend/tests/test_certificate_service.py`

**Interfaces:**
- Consumes: `CertificateCreate.machine_binding` / `.machine_codes`（Task 3）、`dump_machine_codes`（Task 1）
- Produces: 新申请与续期产出的证书都带上 `machine_binding` / `machine_codes`

- [ ] **Step 1: 写失败测试**

在 `backend/tests/test_certificate_service.py` 末尾追加（沿用该文件既有的
`_pem_pair` / 内存库 / `User`/`Customer` fixtures 写法）：

```python
@pytest.mark.asyncio
async def test_renewal_preserves_machine_binding():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)

    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    async with session_factory() as session:
        admin = User(
            username="renew-mb-admin",
            email="renew-mb@example.com",
            password_hash="x",
            role="admin",
            is_active=True,
        )
        session.add(admin)
        await session.flush()

        old = Certificate(
            customer_name="测试医院",
            product_name="无纸化病案归档",
            product_code="ofdconvert-standalone",
            machine_binding="strict",
            machine_codes='["ABC123"]',
            start_date=datetime.date(2026, 1, 1),
            end_date=datetime.date(2027, 1, 1),
            status="active",
            is_permanent=False,
            applicant_id=admin.id,
        )
        session.add(old)
        await session.commit()

        await renew_certificate(old.id, session, admin)
        stored = (
            await session.execute(
                select(Certificate).where(
                    Certificate.id != old.id, Certificate.customer_name == "测试医院"
                )
            )
        ).scalars().first()

        assert stored.machine_binding == "strict"
        assert stored.machine_codes == '["ABC123"]'

    await engine.dispose()
```

该文件顶部若尚未导入 `renew_certificate`，在导入 `approve_certificate` 处一并加入。

- [ ] **Step 2: 运行测试确认失败**

Run: `./venv/bin/python -m pytest tests/test_certificate_service.py::test_renewal_preserves_machine_binding -v`
Expected: FAIL — `assert None == 'strict'`（续期未复制绑定字段）

- [ ] **Step 3: 实现**

在 `backend/app/api/certificates.py` 顶部导入区追加：

```python
from app.services.machine_codes import dump_machine_codes
```

`create_certificate` 的 `Certificate(...)`（约 `:375`），在 `product_code=data.product_code,` 之后插入：

```python
        machine_binding=machine_binding,
        machine_codes=dump_machine_codes(data.machine_codes),
```

其中 `machine_binding` 由下面的归一化块算出（见「服务端白名单校验」）。

`renew_certificate` 的 `Certificate(...)`（约 `:580`），在 `product_code=old.product_code,` 之后插入：

```python
        machine_binding=old.machine_binding,
        machine_codes=old.machine_codes,
```

**服务端归一化 + 白名单校验**：`machine_binding` 来自请求体，不能只依赖前端下拉；而且要在此处
**承接「不绑定存 NULL」这条全局约束**（Task 3 评审指出该约束当时没有强制点）。
在 `create_certificate` 取到 `data` 之后、构造 `Certificate` 之前插入：

```python
    # 归一化并白名单校验：库里只允许 NULL（不绑定）或 'strict'。
    # 空串与 'none' 一律落成 NULL —— 它们语义相同，但库里只保留一种表示，
    # 避免出现「哪个假值才算不绑」的歧义。
    machine_binding = (data.machine_binding or "").strip().lower()
    if machine_binding in ("", "none"):
        machine_binding = None
    elif machine_binding != "strict":
        raise HTTPException(status_code=400, detail="绑定方式只能是「不绑定」或「严格绑定」")
```

`build_license_claims` 也会对未知取值抛 `ValueError`，但那是**签发阶段**；这条让错误在
**申请阶段**就以明确的 400 暴露。两者都保留——前者是纵深防御，后者是早期反馈。

- [ ] **Step 4: 运行测试确认通过**

Run: `./venv/bin/python -m pytest tests/ -v`
Expected: 全部 PASS

- [ ] **Step 5: 提交**

```bash
git add backend/app/api/certificates.py backend/tests/test_certificate_service.py
git commit -m "feat: persist machine binding on create and renewal"
```

---

### Task 6: 前端——客户弹窗维护机器码

**Files:**
- Modify: `frontend/src/views/Customers.vue`

**Interfaces:**
- Consumes: `CustomerResponse.machine_codes`（Task 3，是字符串数组）
- Produces: 新增/编辑客户时可增删机器码；提交体带 `machine_codes`

- [ ] **Step 1: 表单状态加字段**

`Customers.vue` 的 `formData = reactive({...})`（约 `:291`）在 `contacts: [],` 之后加入：

```javascript
  machine_codes: [],
```

同一文件里给 `formData` 赋值以打开编辑弹窗的地方（加载已有客户到表单的那段），加入：

```javascript
  formData.machine_codes = [...(customer.machine_codes || [])]
```

- [ ] **Step 2: 增删与重置逻辑**

在 `removeContact` 之后加入：

```javascript
const addMachineCode = () => {
  formData.machine_codes.push('')
}

const removeMachineCode = (index) => {
  formData.machine_codes.splice(index, 1)
}
```

在新增客户时的重置逻辑（把 `formData` 清空的那段）里加入：

```javascript
  formData.machine_codes = []
```

- [ ] **Step 3: 模板加一栏**

在客户弹窗表单里、`备注` 那个 `el-form-item` 之前插入：

```html
        <el-form-item label="服务器机器码">
          <div style="width: 100%">
            <div
              v-for="(code, index) in formData.machine_codes"
              :key="index"
              style="display: flex; gap: 8px; align-items: center; margin-bottom: 8px"
            >
              <el-input v-model="formData.machine_codes[index]" placeholder="客户服务器机器码" />
              <el-button link type="danger" @click="removeMachineCode(index)">删除</el-button>
            </div>
            <el-button link type="primary" @click="addMachineCode">+ 添加机器码</el-button>
            <div class="form-tip">申请证书选择「严格绑定」时会自动带出，可临时修改。</div>
          </div>
        </el-form-item>
```

- [ ] **Step 4: 提交体带上字段**

在提交客户的那段对象（`{ name: formData.name, ... }`，约 `:446`）里、`remark` 之后加入：

```javascript
          machine_codes: formData.machine_codes.map(c => (c || '').trim()).filter(Boolean),
```

- [ ] **Step 5: 构建验证**

Run: `cd frontend && npx vite build`
Expected: 构建成功

本仓库无前端测试框架，此处**仅编译验证**，不构成运行时验证——在报告中如实说明。

- [ ] **Step 6: 提交**

```bash
git add frontend/src/views/Customers.vue
git commit -m "feat: edit customer machine codes"
```

---

### Task 7: 前端——申请表单绑定方式

**Files:**
- Modify: `frontend/src/views/Certificates.vue`

**Interfaces:**
- Consumes: `productOptions`（既有）、客户对象上的 `machine_codes`（Task 3）
- Produces: 申请请求体带 `machine_binding` 与 `machine_codes`

- [ ] **Step 1: 表单状态与规则**

`Certificates.vue` 的 `applyForm = reactive({...})`（约 `:232`）加入：

```javascript
  machine_binding: '',
  machine_codes: [],
```

`applyRules`（约 `:249`）加入（用自定义校验，因为"严格绑定才必填"是有条件的）：

```javascript
  machine_codes: [{
    validator: (rule, value, callback) => {
      if (applyForm.machine_binding === 'strict'
          && !(value || []).some(c => (c || '').trim())) {
        callback(new Error('选择严格绑定后，请至少填写一个机器码'))
        return
      }
      callback()
    },
    trigger: 'change',
  }],
```

- [ ] **Step 2: 选择客户时带出机器码**

找到 `applyForm` 与客户列表相关处，新增一个函数并在打开申请弹窗、以及客户切换时调用：

```javascript
const syncMachineCodesFromCustomer = () => {
  const matched = customers.value.find(c => c.id === applyForm.customer_id)
  applyForm.machine_codes = [...(matched?.machine_codes || [])]
}
```

在打开申请弹窗的重置逻辑里，除既有字段外加入：

```javascript
  applyForm.machine_binding = ''
  applyForm.machine_codes = []
```

在 `customer_id` 的 `@change`（若原先没有则补上 `@change="syncMachineCodesFromCustomer"`）
或 `customer_mode` 切换处调用 `syncMachineCodesFromCustomer()`。改动后要保证：
**先选客户再选绑定方式**与**先选绑定方式再选客户**两种顺序，机器码都被正确带出或保持用户已改的值。

- [ ] **Step 3: 机器码增删**

```javascript
const addApplyMachineCode = () => {
  applyForm.machine_codes.push('')
}

const removeApplyMachineCode = (index) => {
  applyForm.machine_codes.splice(index, 1)
}
```

- [ ] **Step 4: 模板加绑定方式与机器码**

在申请表单「软件产品」那个 `el-form-item` **之后**插入（若用 `el-table` 无此结构，
则放在日期字段之前，保持与相邻项一致的层级）：

```html
        <el-form-item label="绑定方式" prop="machine_binding">
          <el-select v-model="applyForm.machine_binding" placeholder="不绑定" clearable style="width: 100%">
            <el-option label="不绑定" value="" />
            <el-option label="严格绑定（限定服务器机器码）" value="strict" />
          </el-select>
        </el-form-item>

        <el-form-item v-if="applyForm.machine_binding === 'strict'" label="服务器机器码" prop="machine_codes">
          <div style="width: 100%">
            <div
              v-for="(code, index) in applyForm.machine_codes"
              :key="index"
              style="display: flex; gap: 8px; align-items: center; margin-bottom: 8px"
            >
              <el-input v-model="applyForm.machine_codes[index]" placeholder="客户服务器机器码" />
              <el-button link type="danger" @click="removeApplyMachineCode(index)">删除</el-button>
            </div>
            <el-button link type="primary" @click="addApplyMachineCode">+ 添加机器码</el-button>
          </div>
        </el-form-item>
```

- [ ] **Step 5: 提交体带上字段**

在申请证书的提交对象里、`product_code` 之后加入：

```javascript
        machine_binding: applyForm.machine_binding || null,
        machine_codes: applyForm.machine_binding === 'strict'
          ? applyForm.machine_codes.map(c => (c || '').trim()).filter(Boolean)
          : [],
```

- [ ] **Step 6: 构建验证**

Run: `cd frontend && npx vite build`
Expected: 构建成功。同样**仅编译验证**，在报告中如实说明。

- [ ] **Step 7: 提交**

```bash
git add frontend/src/views/Certificates.vue
git commit -m "feat: choose machine binding when applying for a certificate"
```

---

### Task 8: 端到端 JDK 验收

**Files:**
- Create: `backend/scripts/verify_machine_binding_jdk.sh`

**Interfaces:**
- Consumes: `build_license_claims`、`create_license_file`、`scripts/verify_with_jdk.sh`（既有）
- Produces: 可重复运行的验收脚本，覆盖命中 / 不命中两条路径

- [ ] **Step 1: 写验收脚本**

创建 `backend/scripts/verify_machine_binding_jdk.sh`：

```bash
#!/bin/bash
# 用真实 LicenseVerifier 验证机器绑定：命中 -> VALID，不命中 -> MACHINE_MISMATCH。
# 依赖既有 scripts/verify_with_jdk.sh 与 LICENSE_CORE / 已编译的 target/classes。
set -euo pipefail

cd "$(dirname "$0")/.."

WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT

./venv/bin/python - "$WORK" <<'PY'
import datetime
import pathlib
import sys
from types import SimpleNamespace

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from app.services.certificate_service import (
    create_license_file,
    import_signing_key_pair,
)
from app.services.license_claims import build_license_claims

out = pathlib.Path(sys.argv[1])

key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
private_pem = key.private_bytes(
    serialization.Encoding.PEM,
    serialization.PrivateFormat.PKCS8,
    serialization.NoEncryption(),
)
public_pem = key.public_key().public_bytes(
    serialization.Encoding.PEM,
    serialization.PublicFormat.SubjectPublicKeyInfo,
)
(out / "public.pem").write_bytes(public_pem)

imported = import_signing_key_pair(private_pem, public_pem)

cert = SimpleNamespace(
    id="cert-mb", customer_id="c-1", customer_name="测试医院",
    product_code="ofdconvert-standalone",
    start_date=datetime.date(2026, 1, 1), end_date=datetime.date(2027, 1, 1),
    is_permanent=False,
    machine_binding="strict", machine_codes='["ABC123"]',
)
imported_key = SimpleNamespace(fingerprint=imported["fingerprint"])
claims = build_license_claims(cert, imported_key,
                              datetime.datetime(2026, 1, 1, tzinfo=datetime.timezone.utc))
(out / "bound.lic").write_text(
    create_license_file(claims, imported["fingerprint"], imported["encrypted_private_key"]),
    encoding="utf-8")
print("wrote", out / "bound.lic", "and", out / "public.pem")
PY

echo "=== 命中机器码 ABC123（忽略大小写：abc123）应 VALID ==="
LICENSE_CORE="${LICENSE_CORE:-}" bash scripts/verify_with_jdk.sh \
  "$WORK/bound.lic" "$WORK/public.pem" abc123

echo "=== 不命中机器码 ZZZ999 应 MACHINE_MISMATCH（非零退出） ==="
if LICENSE_CORE="${LICENSE_CORE:-}" bash scripts/verify_with_jdk.sh \
     "$WORK/bound.lic" "$WORK/public.pem" ZZZ999; then
  echo "FAIL: 不匹配的机器码竟然通过了" >&2
  exit 1
else
  echo "OK: 不匹配的机器码被拒绝"
fi
```

**前置改动：让既有的 `scripts/verify_with_jdk.sh` 接受机器码参数。**
它现在把机器码硬编码成 `"UNUSED"`（第 36 行 `verify(..., "UNUSED", Instant.now())`），
无法用来验证绑定。做两处最小改动：

(a) shell 部分（第 6-7 行附近），新增第三个位置参数：

```bash
LICENSE_FILE="${1:?用法: verify_with_jdk.sh <license.lic> <public_key.pem> [machine_code]}"
PUBLIC_KEY="${2:?用法: verify_with_jdk.sh <license.lic> <public_key.pem> [machine_code]}"
MACHINE_CODE="${3:-UNUSED}"
```

并把最后一行的调用改为传三个参数：

```bash
java -cp "$CP" "$WORK/V.java" "$LICENSE_FILE" "$PUBLIC_KEY" "$MACHINE_CODE"
```

(b) Java 部分（第 29-36 行），把硬编码替换为读第三个参数：

```java
  public static void main(String[] a) throws Exception {
    String machineCode = a.length > 2 ? a[2] : "UNUSED";
    String body = Files.readString(Path.of(a[1]))
        .replaceAll("-----[^-]+-----", "").replaceAll("\\s", "");
    PublicKey key = KeyFactory.getInstance("RSA")
        .generatePublic(new X509EncodedKeySpec(Base64.getDecoder().decode(body)));
    var mapper = new ObjectMapper();
    var snapshot = new LicenseVerifier(mapper)
        .verify(Files.readAllBytes(Path.of(a[0])), key, machineCode, Instant.now());
```

改完确认它单独运行时行为不变：`bash scripts/verify_with_jdk.sh <lic> <pem>`（不传第三个参数）
应与改动前完全一致。

- [ ] **Step 2: 运行验收**

Run: `./scripts/verify_machine_binding_jdk.sh`
Expected: 第一段输出为有效快照（`state = VALID`，退出 0）；第二段输出 `MACHINE_MISMATCH` 且退出非 0。

若 `LICENSE_CORE` 环境变量未设置，脚本会用既有默认路径；若默认路径不存在，先 `export LICENSE_CORE=<ofdconvert-license-core 路径>`。

**不要**对 `data/crm.db` 运行任何东西——本脚本完全在临时目录内工作。

- [ ] **Step 3: 提交**

```bash
git add backend/scripts/verify_machine_binding_jdk.sh backend/scripts/verify_with_jdk.sh
git commit -m "test: verify machine binding against the real license verifier"
```

---

## 依赖顺序

```
Task 1 ──> Task 2 ──┐
                    ├──> Task 5 ──┐
Task 1 ──> Task 3 ──┘            │
Task 3 ──> Task 4                 ├──> Task 8
Task 3 ──> Task 6                 │
Task 3 ──> Task 7 ────────────────┘
```

Task 1 是其余全部的前置（工具模块）。Task 3 是数据层前置。Task 8 需要 Task 5 与 Task 7 都完成。

## 验收标准

1. `./venv/bin/python -m pytest tests/ -v` 全绿。
2. 不绑定证书的载荷中**不存在** `machineBinding` / `machineCodes` 两个键。
3. 严格绑定证书经真实 `LicenseVerifier`：命中机器码 `VALID`，不命中 `MACHINE_MISMATCH`。
4. 严格绑定但机器码为空的申请**无法提交**；即便绕过前端，服务端也拒绝签发。
5. 续期一张严格绑定的证书，新证书继承绑定方式与机器码。
6. `npx vite build` 通过。

## 已知不在本计划范围

- 不展示绑定信息（证书列表/详情不新增列），因此 `CertificateResponse` **刻意不加**这两个字段。
- 不做机器码历史、多服务器分组、变更审批。
- 存量证书无绑定字段，重签时保持无绑定。
