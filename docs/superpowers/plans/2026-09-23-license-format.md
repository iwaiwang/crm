# license.lic 格式对齐 ofdconvert-license-core 实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 让 CRM 证书管理模块签发的 `license.lic` 能通过 `ofdconvert-license-core` 的 `LicenseVerifier` 完整校验。

**Architecture:** 把 `certificate_service.py` 收敛为纯格式/密码学层（只负责「把给定 dict 按规范签名编码」），新增 `license_claims.py` 承担 CRM 业务字段 → `LicenseClaims` 的映射，两者可独立单测。产品代码通过证书上的 `product_code` 列快照，签发时直接读取。

**Tech Stack:** Python 3.14 / FastAPI / SQLAlchemy 2.0 (AsyncSession) / pytest；Vue 3 + Element Plus；验证侧为 JDK 25 + `ofdconvert-license-core`。

**Spec:** `docs/superpowers/specs/2026-09-23-license-format-design.md`

## Global Constraints

- 编码一律 **Base64URL 且无填充**（等价 `Base64.getUrlEncoder().withoutPadding()`）。
- 载荷键名只允许 `LicenseClaims` 已定义字段：`licenseId`、`customerId`、`customerName`、`product`、`machineBinding`、`issuedAt`、`notBefore`、`expiresAt`、`keyId`、`maxConcurrency`、`machineCodes`、`features`。
- 日期一律 **UTC 日界**：开始 `T00:00:00Z`，结束 `T23:59:59.999999Z`。
- `maxConcurrency` 固定为 `1`。
- 信封 `version` 为 `3`。
- `product` 取值必须等于 `ofdconvert-standalone`（下游 `LicenseVerifier.PRODUCT` 硬校验）。
- 不在载荷中写入 `serial` / `is_permanent` / `key_fingerprint`。
- 测试命令一律在 `backend/` 下执行：`./venv/bin/python -m pytest tests/ -v`。

---

### Task 1: `create_license_file` 改用 Base64URL 无填充

**Files:**
- Modify: `backend/app/services/certificate_service.py:127-168`（`create_license_file` 与其后的 `verify_license_file`）
- Modify: `backend/app/api/certificates.py:437`
- Test: `backend/tests/test_certificate_service.py`

**Interfaces:**
- Consumes: 无
- Produces:
  - `create_license_file(payload: dict, fingerprint: str, encrypted_private_key: str) -> str`
    （**参数顺序变更**，原为 `(encrypted_private_key, fingerprint, payload)`）
  - `LICENSE_ENVELOPE_VERSION: int = 3`
  - `decode_license_field(value: str) -> bytes` — 测试与回填校验用，按 Base64URL 补填充解码

> **执行中发现的计划缺漏（已纳入 Task 1）：** `verify_license_file`（同文件 `:152-168`）
> 硬编码了 `version != 2` 并用标准 `base64.b64decode` 解码。Task 1 改掉编码后它会拒绝自己
> 产出的信封，导致 `test_import_sign_and_verify_license` 与 `test_rejects_tampered_payload`
> 由绿转红。二者必须同批修改，否则测试套件在 Task 1-3 期间持续为红，Task 4 Step 1 的
> 「全部 PASS」前提不成立。

- [ ] **Step 1: 写失败测试**

在 `backend/tests/test_certificate_service.py` 末尾追加：

```python
def test_envelope_uses_unpadded_base64url():
    private_pem, public_pem = _pem_pair()
    imported = certificate_service.import_signing_key_pair(private_pem, public_pem)
    payload = {"licenseId": "L-1", "product": "ofdconvert-standalone"}

    content = certificate_service.create_license_file(
        payload, imported["fingerprint"], imported["encrypted_private_key"]
    )
    document = json.loads(content)

    assert document["version"] == 3
    for field in ("payload", "signature"):
        value = document[field]
        assert "+" not in value, f"{field} 含标准 Base64 的 +"
        assert "/" not in value, f"{field} 含标准 Base64 的 /"
        assert "=" not in value, f"{field} 含填充"
        # 无填充的 URL-safe 串必须能被标准 urlsafe 解码器（补齐后）解出
        certificate_service.decode_license_field(value)
```

- [ ] **Step 2: 运行测试确认失败**

Run: `./venv/bin/python -m pytest tests/test_certificate_service.py::test_envelope_uses_unpadded_base64url -v`
Expected: FAIL — `TypeError`（参数顺序不符）或 `AttributeError: module ... has no attribute 'decode_license_field'`

- [ ] **Step 3: 实现**

将 `backend/app/services/certificate_service.py:127-149` 的 `create_license_file` 整体替换为：

```python
LICENSE_ENVELOPE_VERSION = 3


def _b64url_encode(raw: bytes) -> str:
    """Base64URL 无填充编码，对应 Java 的 Base64.getUrlEncoder().withoutPadding()。"""
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def decode_license_field(value: str) -> bytes:
    """解码信封中的 payload/signature；无填充的 Base64URL 需先补齐长度。"""
    padded = value + "=" * (-len(value) % 4)
    return base64.urlsafe_b64decode(padded)


def create_license_file(payload: dict, fingerprint: str, encrypted_private_key: str) -> str:
    """对规范化载荷签名，返回可直接下载的 license.lic 内容。"""
    payload_bytes = json.dumps(
        payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    private_key = serialization.load_pem_private_key(
        decrypt_signing_private_key(encrypted_private_key),
        password=None,
        backend=default_backend(),
    )
    signature = private_key.sign(payload_bytes, padding.PKCS1v15(), hashes.SHA256())
    document = {
        "format": "pyxis-license",
        "version": LICENSE_ENVELOPE_VERSION,
        "algorithm": "RS256",
        "key_fingerprint": fingerprint,
        "payload": _b64url_encode(payload_bytes),
        "signature": _b64url_encode(signature),
    }
    return json.dumps(document, ensure_ascii=False, indent=2)
```

同步更新 `backend/app/api/certificates.py:437` 的调用为：

```python
            cert.license_file = create_license_file(
                payload,
                signing_key.fingerprint,
                signing_key.encrypted_private_key,
            )
```

（此时 `payload` 仍是旧的 snake_case 结构，Task 2 会替换它。）

同步更新测试中两处旧调用（`tests/test_certificate_service.py:54`、`:78`）为新参数顺序，例如：

```python
    license_content = certificate_service.create_license_file(
        payload, imported["fingerprint"], imported["encrypted_private_key"]
    )
```

- [ ] **Step 4: 运行测试确认通过**

Run: `./venv/bin/python -m pytest tests/test_certificate_service.py -v`
Expected: `test_envelope_uses_unpadded_base64url` PASS

- [ ] **Step 5: 提交**

```bash
git add backend/app/services/certificate_service.py backend/app/api/certificates.py backend/tests/test_certificate_service.py
git commit -m "fix: encode license envelope with unpadded base64url"
```

---

### Task 2: 新增 `build_license_claims` 载荷映射

**Files:**
- Create: `backend/app/services/license_claims.py`
- Test: `backend/tests/test_license_claims.py`

**Interfaces:**
- Consumes: `create_license_file(payload, fingerprint, encrypted_private_key)`（Task 1）
- Produces: `build_license_claims(cert, signing_key, issued_at) -> dict`

  - `cert`：`app.models.certificate.Certificate`，需具备 `id`、`customer_id`、`customer_name`、`product_code`、`start_date`、`end_date`、`is_permanent`
  - `signing_key`：`app.models.certificate_signing_key.CertificateSigningKey`，需具备 `fingerprint`
  - `issued_at`：`datetime.datetime`（带时区，UTC）
  - 返回仅含 `LicenseClaims` 已定义字段的 dict

- [ ] **Step 1: 写失败测试**

创建 `backend/tests/test_license_claims.py`：

```python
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
```

- [ ] **Step 2: 运行测试确认失败**

Run: `./venv/bin/python -m pytest tests/test_license_claims.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'app.services.license_claims'`

- [ ] **Step 3: 实现**

创建 `backend/app/services/license_claims.py`：

```python
"""把 CRM 证书字段映射为 ofdconvert LicenseClaims 载荷。

字段定义以 ofdconvert-license-core 的 LicenseClaims 为准，仅输出其已声明的键。
下游用 @JsonIgnoreProperties(ignoreUnknown = true) 解析，但类注释要求载荷保持最小，
以兼容「未知字段即失败」的老构建，因此不得夹带 CRM 自有字段。
"""
import datetime

MAX_CONCURRENCY = 1

# LicenseClaims 已定义的键，用于自检防止夹带
ALLOWED_CLAIM_KEYS = frozenset({
    "licenseId",
    "customerId",
    "customerName",
    "product",
    "machineBinding",
    "issuedAt",
    "notBefore",
    "expiresAt",
    "keyId",
    "maxConcurrency",
    "machineCodes",
    "features",
})


def _as_utc_instant(value: datetime.datetime) -> str:
    """转成 Java Instant.parse 可解析的 ISO-8601 UTC 时刻。"""
    return value.astimezone(datetime.timezone.utc).isoformat().replace("+00:00", "Z")


def _day_start(value: datetime.date) -> str:
    return _as_utc_instant(
        datetime.datetime.combine(value, datetime.time.min, tzinfo=datetime.timezone.utc)
    )


def _day_end(value: datetime.date) -> str:
    return _as_utc_instant(
        datetime.datetime.combine(value, datetime.time.max, tzinfo=datetime.timezone.utc)
    )


def build_license_claims(cert, signing_key, issued_at: datetime.datetime) -> dict:
    """组装 LicenseClaims 载荷。product_code 缺失时抛 ValueError。"""
    product_code = (getattr(cert, "product_code", None) or "").strip()
    if not product_code:
        raise ValueError("证书缺少产品代码，无法签发许可证")

    claims = {
        "licenseId": cert.id,
        "product": product_code,
        "issuedAt": _as_utc_instant(issued_at),
        "notBefore": _day_start(cert.start_date),
        "keyId": signing_key.fingerprint,
        "maxConcurrency": MAX_CONCURRENCY,
    }
    if cert.customer_id:
        claims["customerId"] = cert.customer_id
    if cert.customer_name:
        claims["customerName"] = cert.customer_name
    if not cert.is_permanent:
        claims["expiresAt"] = _day_end(cert.end_date)

    unknown = set(claims) - ALLOWED_CLAIM_KEYS
    if unknown:
        raise ValueError(f"载荷含 LicenseClaims 未定义的键: {sorted(unknown)}")
    return claims
```

- [ ] **Step 4: 运行测试确认通过**

Run: `./venv/bin/python -m pytest tests/test_license_claims.py -v`
Expected: 6 passed

- [ ] **Step 5: 提交**

```bash
git add backend/app/services/license_claims.py backend/tests/test_license_claims.py
git commit -m "feat: map certificate fields to ofdconvert license claims"
```

---

### Task 3: 证书模型与 Schema 增加 `product_code`

**Files:**
- Modify: `backend/app/models/certificate.py:17`
- Modify: `backend/app/schemas/certificate.py:7-29`、`:42-70`
- Test: `backend/tests/test_certificate_model.py`

**Interfaces:**
- Consumes: 无
- Produces:
  - `Certificate.product_code: Column(String(50), nullable=True)` — 供 Task 2 的 `build_license_claims` 读取
  - `CertificateCreate.product_code: Optional[str]`（缺省 `None`，仅作兼容）
  - `CertificateResponse.product_code: Optional[str]`

- [ ] **Step 1: 写失败测试**

创建 `backend/tests/test_certificate_model.py`：

```python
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
```

- [ ] **Step 2: 运行测试确认失败**

Run: `./venv/bin/python -m pytest tests/test_certificate_model.py -v`
Expected: FAIL — `TypeError: 'product_code' is an invalid keyword argument for Certificate`

- [ ] **Step 3: 实现**

在 `backend/app/models/certificate.py:17` 之后插入：

```python
    product_code = Column(String(50), nullable=True, comment="下游产品代码，用于许可证 product 字段")
```

在 `backend/app/schemas/certificate.py` 的 `CertificateCreate` 中 `product_name` 之后插入：

```python
    product_code: Optional[str] = Field(None, max_length=50, description="下游产品代码")
```

并在 `CertificateResponse` 的 `product_name: str` 之后插入：

```python
    product_code: Optional[str] = None
```

数据库列由 `app/database.py` 的 `auto_migrate_columns()` 在启动时自动补齐（`ALTER TABLE certificates ADD COLUMN product_code VARCHAR(50)`），无需手写迁移。

- [ ] **Step 4: 运行测试确认通过**

Run: `./venv/bin/python -m pytest tests/test_certificate_model.py -v`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add backend/app/models/certificate.py backend/app/schemas/certificate.py backend/tests/test_certificate_model.py
git commit -m "feat: add product_code column to certificates"
```

---

### Task 4: 签发链路改用新载荷并校验产品代码

**Files:**
- Modify: `backend/app/api/certificates.py:311-360`（create）、`:417-451`（approve）、`:595`（download 版本判断）
- Test: `backend/tests/test_certificate_service.py`（修 fixture + 修正版本断言 + 新增端到端断言）

**Interfaces:**
- Consumes: `build_license_claims(cert, signing_key, issued_at)`（Task 2）、`create_license_file(payload, fingerprint, encrypted_private_key)`（Task 1）、`Certificate.product_code`（Task 3）
- Produces: `approve_certificate` 签发的 `cert.license_file` 为符合规范的 v3 许可证，且 `cert.license_version == LICENSE_ENVELOPE_VERSION`

> **Task 1 评审发现的计划缺漏（已纳入 Task 4）：** 签发路径 `certificates.py:444` 写死
> `cert.license_version = 2`，下载路径 `:595` 以 `cert.license_version == 2` 判断走新版分支。
> Task 8 回填会把证书置为 3，届时 `:595` 不再命中，落到 `:602`
> `if not cert.private_key_pem or not cert.certificate_pem`，而新版签发路径已在
> `:447-448` 把这两个字段置为 `None` —— 结果是**一份完全有效的许可证下载报 400
> 「许可证文件不完整」**。`:444` 与 `:595` 必须同批修正，否则 Task 8 一定踩到。

- [ ] **Step 1: 修复现存失败用例**

`tests/test_certificate_service.py::test_final_approval_uses_active_fixed_signing_key` 当前因 `customer_name` NOT NULL 失败。在该测试构造 `Certificate` 处（约 `:125`）补上缺失字段：

```python
        certificate = Certificate(
            customer_id=customer.id,
            customer_name="测试医院",
            product_name="病案系统",
            product_code="ofdconvert-standalone",
            start_date=datetime.date(2026, 1, 1),
            end_date=datetime.date(2027, 1, 1),
            status="approved",
            applicant_id=admin.id,
        )
```

同一测试在约 `:141` 处把签发结果断言为旧版本号，也要一并改，否则会把错误值固定下来：

```python
        assert response.license_version == 3
```

Run: `./venv/bin/python -m pytest tests/test_certificate_service.py -v`
Expected: 全部 PASS（此时仍在用旧载荷结构；本步先让套件回到绿，Step 3 再换载荷）

- [ ] **Step 2: 写失败测试（端到端载荷形状）**

在同文件追加：

```python
def test_issued_license_payload_matches_license_claims():
    """签发结果必须是 LicenseClaims 形状，且日期可被 Java Instant.parse 解析。"""
    import datetime as dt
    import re

    private_pem, public_pem = _pem_pair()
    imported = certificate_service.import_signing_key_pair(private_pem, public_pem)
    from app.services.license_claims import build_license_claims
    from types import SimpleNamespace

    cert = SimpleNamespace(
        id="cert-1",
        customer_id="c-1",
        customer_name="测试医院",
        product_code="ofdconvert-standalone",
        start_date=dt.date(2026, 1, 1),
        end_date=dt.date(2027, 1, 1),
        is_permanent=False,
    )
    key = SimpleNamespace(fingerprint=imported["fingerprint"])
    issued_at = dt.datetime(2026, 1, 1, 0, 0, 0, tzinfo=dt.timezone.utc)

    claims = build_license_claims(cert, key, issued_at)
    content = certificate_service.create_license_file(
        claims, imported["fingerprint"], imported["encrypted_private_key"]
    )
    document = json.loads(content)
    decoded = json.loads(certificate_service.decode_license_field(document["payload"]))

    assert decoded["product"] == "ofdconvert-standalone"
    assert decoded["notBefore"] == "2026-01-01T00:00:00Z"
    assert decoded["expiresAt"] == "2027-01-01T23:59:59.999999Z"
    assert not (set(decoded) & {"serial", "is_permanent", "key_fingerprint"})
    # Java Instant.parse 只接受完整时刻，纯日期会抛 DateTimeParseException
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?Z", decoded["notBefore"])
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?Z", decoded["expiresAt"])
```

Run: `./venv/bin/python -m pytest tests/test_certificate_service.py::test_issued_license_payload_matches_license_claims -v`
Expected: PASS（Task 2 已实现映射）

- [ ] **Step 3: 替换签发端载荷构造**

将 `backend/app/api/certificates.py:421-441` 的整段（从 `customer_name = ...` 到 `create_license_file` 调用结束）替换为：

```python
        customer_name = cert.customer_name or (cert.customer.name if cert.customer else "Unknown")
        cert.cert_serial = f"SN-{uuid.uuid4().hex[:16].upper()}"
        issued_at = datetime.now(timezone.utc)
        try:
            payload = build_license_claims(cert, signing_key, issued_at)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        try:
            cert.license_file = create_license_file(
                payload,
                signing_key.fingerprint,
                signing_key.encrypted_private_key,
            )
        except Exception as exc:
            raise HTTPException(status_code=500, detail="签发私钥无法解密或签名失败，请检查主加密密钥") from exc
```

并在文件顶部导入区（`:31` 附近，`create_license_file` 旁）追加：

```python
from app.services.license_claims import build_license_claims
```

注意 `customer_name` 局部变量在替换后不再用于构造 payload；`cert.customer_name` 已在申请时写入，`build_license_claims` 直接读取它。若该变量在后续代码中无其他引用，一并删除以避免未使用告警。

**同一步内还要改两处版本号，否则 Task 8 回填后下载必然 400：**

(a) `backend/app/api/certificates.py:444` 的 `cert.license_version = 2` 改为：

```python
        cert.license_version = LICENSE_ENVELOPE_VERSION
```

并在 `certificates.py` 顶部导入区（`from app.services.certificate_service import ...` 处）加入 `LICENSE_ENVELOPE_VERSION`。

(b) `backend/app/api/certificates.py:595` 的判断改为按「是否持有已签名许可证」分流，不再硬编码版本号：

```python
    if cert.license_file:
```

旧版 X.509 证书（`SN-1447368038872408` 等）的 `license_file` 为 `None`，仍会落到下方的 ZIP 分支，行为不变。

(c) `backend/app/api/certificates.py` 的 `create_certificate` 构造 `Certificate(...)` 处（约 `:338-347`）
必须把 Task 3 加进 `CertificateCreate` 的字段落库，否则新证书的 `product_code` 永远是 NULL，
签发时 `build_license_claims` 会直接报「证书缺少产品代码，无法签发许可证」：

```python
        product_name=data.product_name,
        product_code=data.product_code,
```

(d) `_cert_to_response`（`backend/app/api/certificates.py:75-101`）用的是**显式关键字参数**构造
`CertificateResponse`，不是 `from_attributes`。Task 3 只加了 schema 字段而没有在此处传值，
所以该字段会恒为 `None`。在 `product_name=cert.product_name,` 之后补一行：

```python
        product_code=cert.product_code,
```

> **Task 3 评审发现的计划缺漏（已纳入 Task 4）：** (c) 与 (d) 都源自计划把「加字段」与
> 「接线」拆到了不同任务却没有指定接线归属。计划里没有任何一个任务拥有 `_cert_to_response`
> 或 `create_certificate` 的字段透传，若不补进 Task 4，`product_code` 会一路为 NULL，
> 整条签发链在运行时才失败。

(e) **前端下载文件名同步（Task 4 修轮并入）：** `frontend/src/views/Certificates.vue:452`
按 `row.license_version === 2` 决定下载文件名。本任务把签发版本改为 3 后，前端会给一份
有效的 `license.lic` 命名为 `certificate_<serial>.zip`（后端 `:590-594` 实际返回原始 JSON）。
改为与版本号解耦：

```javascript
    a.download = row.license_version
      ? 'license.lic'
      : `certificate_${row.cert_serial}.zip`
```

> **Task 4 评审发现的计划缺漏：** 计划把「改版本号」的任务与「消费版本号」的前端拆开，
> 却没有任务负责后者的同步 —— 与 (c)/(d) 同源：**改字段/改值的任务必须连带其所有消费者**。

(f) **续期路径补 `product_code`（Task 4 修轮 2 并入）：** `renew_certificate`
（`backend/app/api/certificates.py:546-554`）复制旧证书的 `customer_id` / `customer_name` /
`product_name` / 日期，但没有复制 `product_code`。续期出来的新证书该列为 NULL，
走到终审时 `build_license_claims` 抛 `ValueError` → HTTP 400「证书缺少产品代码，无法签发许可证」，
**续期永远签发不出来**；所有已签发证书都可续期，故此路径可被普遍触发。
在 `product_name=old.product_name,` 之后补：

```python
        product_code=old.product_code,
```

并补一条回归测试：对一张非永久的 active 证书调用 `renew_certificate`，断言新证书继承了
源证书的 `product_code`。

> **根因汇总：** (c)(d)(e)(f) 是同一个计划缺陷的四个面 —— 计划**新增/变更了一个字段或数值，
> 却没有枚举并指定它的全部读写点**（创建、序列化、续期、前端命名、下载分流）。
> 后续任务起草时应把「字段的全部消费者」作为独立检查项。

- [ ] **Step 4: 运行全部测试**

Run: `./venv/bin/python -m pytest tests/ -v`
Expected: 全部 PASS

- [ ] **Step 5: 提交**

```bash
git add backend/app/api/certificates.py backend/tests/test_certificate_service.py
git commit -m "feat: issue v3 licenses with ofdconvert license claims"
```

---

### Task 5: `/products` 与产品设置项支持产品代码

**Files:**
- Modify: `backend/app/api/certificates.py:163-187`
- Modify: `backend/app/schemas/certificate.py`（新增 `CertificateProduct`）
- Test: `backend/tests/test_certificate_products.py`

**Interfaces:**
- Consumes: `Certificate.product_code`（Task 3）
- Produces:
  - `CertificateProduct(name: str, code: Optional[str])` Pydantic 模型
  - `GET /api/certificates/products` → `list[CertificateProduct]`
  - 设置项 `cert_product_names` 新格式 `[{"name": str, "code": str}]`

- [ ] **Step 1: 写失败测试**

创建 `backend/tests/test_certificate_products.py`：

```python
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
```

- [ ] **Step 2: 运行测试确认失败**

Run: `./venv/bin/python -m pytest tests/test_certificate_products.py -v`
Expected: FAIL — `ImportError: cannot import name '_parse_product_mapping'`

- [ ] **Step 3: 实现**

在 `backend/app/schemas/certificate.py` 末尾追加：

```python
class CertificateProduct(BaseModel):
    name: str
    code: Optional[str] = None
```

在 `backend/app/api/certificates.py` 的 `_require_admin` 之前插入：

```python
def _parse_product_mapping(raw: Optional[str]) -> dict:
    """把 cert_product_names 设置解析为 {名称: 代码或 None}。

    兼容旧格式 ["名称"] 与新格式 [{"name": "...", "code": "..."}]。
    """
    if not raw:
        return {}
    try:
        configured = json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return {}
    if not isinstance(configured, list):
        return {}

    mapping = {}
    for entry in configured:
        if isinstance(entry, dict):
            name = str(entry.get("name") or "").strip()
            code = str(entry.get("code") or "").strip() or None
        else:
            name = str(entry).strip()
            code = None
        if name:
            mapping[name] = code
    return mapping
```

将 `get_certificate_products`（`:163-187`）整体替换为：

```python
@router.get("/products", response_model=list[CertificateProduct])
async def get_certificate_products(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """返回产品名称与对应产品代码，供筛选与申请表单使用。

    名称集合取「证书记录中用过的名称」∪「设置项配置的名称」，以便搜索仍能覆盖历史产品。

    产品代码**只以设置项为权威**：证书行上遗留的 `product_code` 是历史快照，
    不参与本接口的代码解析，同名多历史代码时也不会产生顺序相关的任意结果。
    未在设置项中配置代码的名称，其 code 为 null，不应用于签发。
    """
    result = await db.execute(
        select(Certificate.product_name)
        .where(Certificate.product_name.isnot(None))
        .distinct()
        .order_by(Certificate.product_name)
    )
    names = {(name or "").strip() for name in result.scalars().all() if (name or "").strip()}

    setting_result = await db.execute(
        select(Setting.value).where(Setting.key == SettingKeys.CERT_PRODUCT_NAMES)
    )
    mapping = _parse_product_mapping(setting_result.scalar_one_or_none())

    names.update(mapping)
    return [
        CertificateProduct(name=name, code=mapping.get(name))
        for name in sorted(names)
    ]
```

在 `backend/app/api/certificates.py` 的 schema 导入处追加 `CertificateProduct`。

- [ ] **Step 4: 运行测试确认通过**

Run: `./venv/bin/python -m pytest tests/test_certificate_products.py -v`
Expected: 4 passed

- [ ] **Step 5: 前端同步适配（不得留到 Task 7）**

`/products` 的响应形状在本任务内从 `list[str]` 变为 `[{name, code}]`，而**调用点立刻就会坏**：
`frontend/src/views/Certificates.vue:29`（搜索下拉）与 `:154`（申请下拉）都是
`v-for="name in productNames"` 直接当字符串渲染，`:295` 把响应整个赋给 `productNames`。
若把前端适配留到 Task 7，Task 5→7 之间 master 处于「产品下拉渲染异常」状态。

本步只做**保持现状可用**的最小适配（Task 7 再改为受控选择）：

```javascript
    productOptions.value = await getCertificateProducts()
```

并把 `Certificates.vue` 中两处模板临时改为只取名称：

```html
            <el-option v-for="item in productOptions" :key="item.name" :label="item.name" :value="item.name" />
```

即 Task 5 结束时，下拉行为与改动前完全一致（仍按名称、仍允许手输），只是数据源换成了新结构。
**不要**在本任务里做申请表单的受控化改造 —— 那是 Task 7 的范围。

- [ ] **Step 6: 提交**

```bash
git add backend/app/api/certificates.py backend/app/schemas/certificate.py backend/tests/test_certificate_products.py frontend/src/views/Certificates.vue
git commit -m "feat: expose product codes in certificate products endpoint"
```

---

### Task 6: 前端——设置页产品列表可填代码

**Files:**
- Modify: `frontend/src/views/Settings.vue:246`（模板）、`:610`、`:619-628`、`:853-861`、`:1165-1170`

**Interfaces:**
- Consumes: `cert_product_names` 新格式（Task 5）
- Produces: 保存时写 `[{"name", "code"}]`

- [ ] **Step 1: 加载时同时兼容旧格式**

先在 `<script setup>` 内、`certificateForm` 定义附近加一个去重助手（加载与保存共用）：

```javascript
// 按名称去重：模板用 :key="item.name"，重名会产生重复 key 并可能删错行。
// 旧实现靠加载时的 new Set 达到同样效果，本次在加载与保存两端都保证。
const dedupeProductsByName = (list) => {
  const seen = new Set()
  return (list || []).filter(entry => {
    const name = (entry?.name || '').trim()
    if (!name || seen.has(name)) return false
    seen.add(name)
    return true
  })
}
```

然后将 `Settings.vue:853-861` 替换为：

```javascript
    const certProductNamesSetting = response.items?.find(item => item.key === 'cert_product_names')
    try {
      const parsed = JSON.parse(certProductNamesSetting?.value || '[]')
      certificateForm.product_names = Array.isArray(parsed)
        ? dedupeProductsByName(
            parsed.map(entry => {
              if (entry && typeof entry === 'object') {
                return { name: String(entry.name ?? '').trim(), code: String(entry.code ?? '').trim() }
              }
              return { name: String(entry ?? '').trim(), code: '' }
            })
          )
        : []
    } catch {
      certificateForm.product_names = []
    }
```

- [ ] **Step 2: 调整增删逻辑**

`Settings.vue:610` 的 `product_names: []` 保持不变。把 `:616-629` 的两个函数替换为对象形式
（现有名字是 `newCertificateProduct` / `addCertificateProduct` / `removeCertificateProduct`，保持不变以免改动模板调用点）：

```javascript
const addCertificateProduct = () => {
  const name = (newCertificateProduct.value || '').trim()
  if (!name) return
  if (certificateForm.product_names.some(entry => entry.name === name)) {
    ElMessage.warning('该产品名称已存在')
    return
  }
  certificateForm.product_names.push({ name, code: '' })
  newCertificateProduct.value = ''
}

const removeCertificateProduct = (index) => {
  certificateForm.product_names.splice(index, 1)
}
```

- [ ] **Step 3: 模板改为名称 + 代码两栏**

把 `Settings.vue:245-253` 的 `el-tag` 列表替换为两栏输入（保留原有的加号输入框与
`addCertificateProduct` 调用点，`:255-259` 不动）：

```html
                <div class="payer-companies-list">
                  <div
                    v-for="(item, index) in certificateForm.product_names"
                    :key="item.name"
                    class="product-name-row"
                  >
                    <el-input v-model="item.name" placeholder="产品名称（证书上展示）" style="flex: 1" />
                    <el-input
                      v-model="item.code"
                      placeholder="产品代码，如 ofdconvert-standalone"
                      style="flex: 1"
                    />
                    <el-button link type="danger" @click="removeCertificateProduct(index)">删除</el-button>
                  </div>
                </div>
```

在 `<style scoped>` 中追加：

```css
.product-name-row { display: flex; gap: 8px; align-items: center; margin-bottom: 8px; }
```

- [ ] **Step 4: 保存时写回对象数组**

`Settings.vue:1165-1170` 保持不变 —— `certificateForm.product_names` 现在已是 `[{name, code}]`，`JSON.stringify` 直接得到新格式：

```javascript
    await upsertSetting('cert_product_names', {
      value: JSON.stringify(dedupeProductsByName(certificateForm.product_names)),
      description: '证书管理中的软件产品名称与产品代码列表',
      is_public: false,
      value_type: 'json',
    })
```

- [ ] **Step 5: 手工验证**

启动前后端，进入「系统设置 → 证书设置」，确认：
- 已有产品名以「名称 + 代码」两栏显示
- 可新增、删除、编辑代码
- 保存后刷新页面内容仍在

- [ ] **Step 6: 提交**

```bash
git add frontend/src/views/Settings.vue
git commit -m "feat: edit product codes in certificate settings"
```

---

### Task 7: 前端——申请表单改为受控产品选择

**Files:**
- Modify: `frontend/src/views/Certificates.vue:28-29`（搜索）、`:145-156`（申请表单）、`:223`、`:229-236`、`:295-297`、`:376`

**Interfaces:**
- Consumes: `GET /api/certificates/products` → `[{name, code}]`（Task 5）
- Produces: 申请请求体含 `product_code`

**注意：这是一处有意的行为变更。** 申请表原先用 `allow-create` 允许手输任意产品名；
自由输入的名称没有产品代码，签发出的许可证必然被下游判 `PRODUCT_MISMATCH`。
因此申请表单改为只能从「已配置代码」的产品中选择。搜索筛选仍可用全部名称。

- [ ] **Step 1: 拆分选项来源**

**注意：** `productOptions`（`[{ name, code }]`）已由 Task 5 引入并在 `:295` 处赋值，
本任务**不要**重新创建它，也不要再引用已不存在的 `productNames`。只需在其旁新增两个派生：

```javascript
const filterProductNames = computed(() => productOptions.value.map(p => p.name))
const applyProductOptions = computed(() => productOptions.value.filter(p => p.code))
```

并在文件顶部确保已导入 `computed`（若未导入则补 `import { computed, ref } from 'vue'`）。

- [ ] **Step 2: 更新加载逻辑**

把 `Certificates.vue:295-297` 替换为：

```javascript
  try {
    productOptions.value = await getCertificateProducts()
  } catch {
    productOptions.value = []
  }
```

- [ ] **Step 3: 更新搜索下拉**

把 `Certificates.vue:29` 替换为：

```html
            <el-option v-for="name in filterProductNames" :key="name" :label="name" :value="name" />
```

- [ ] **Step 4: 申请表单改为受控 + 自动带出代码**

把 `Certificates.vue:145-156` 替换为：

```html
        <el-form-item label="软件产品" prop="product_code">
          <el-select
            v-model="applyForm.product_code"
            filterable
            placeholder="请选择已配置产品代码的产品"
            style="width: 100%"
            @change="handleApplyProductChange"
          >
            <el-option
              v-for="item in applyProductOptions"
              :key="item.code"
              :label="`${item.name}（${item.code}）`"
              :value="item.code"
            />
          </el-select>
        </el-form-item>
```

在 `<script setup>` 中新增：

```javascript
const handleApplyProductChange = (code) => {
  const matched = applyProductOptions.value.find(item => item.code === code)
  applyForm.product_name = matched ? matched.name : ''
}
```

- [ ] **Step 5: 更新表单状态与校验**

> **Task 7 执行中发现的计划缺漏：** 原 Step 4 的标记保留了 `prop="product_name"`，
> 而 Step 5 又把校验规则改挂到 `product_code`。Element Plus 按 form-item 的 `prop` 查找规则，
> 二者不一致会让校验**静默失效**。`prop` 必须同步改为 `product_code`。

`Certificates.vue:229-236` 与 `:249`：把 `applyForm` 的 `product_name` 保留，新增 `product_code: ''`；校验规则改为校验 `product_code`：

```javascript
  product_code: [{ required: true, message: '请选择产品', trigger: 'change' }],
```

`Certificates.vue:362` 的重置语句补上 `applyForm.product_code = ''`。

`Certificates.vue:376` 的提交体补上字段：

```javascript
        product_name: applyForm.product_name,
        product_code: applyForm.product_code || null,
```

- [ ] **Step 6: 手工验证**

启动前后端，进入证书管理：
- 申请表单的产品下拉只列出配置了代码的产品，且不能手输
- 选择后名称与代码一并进入请求体
- 搜索框仍能按全部历史产品名筛选

- [ ] **Step 7: 提交**

```bash
git add frontend/src/views/Certificates.vue
git commit -m "feat: require product code when applying for a certificate"
```

---

### Task 8: 回填脚本与真实 JDK 验签验收

**Files:**
- Create: `backend/app/scripts/__init__.py`
- Create: `backend/app/scripts/reissue_licenses.py`（执行入口 `python -m app.scripts.reissue_licenses`）
- Create: `backend/tests/test_reissue_licenses.py`
- Create: `backend/scripts/verify_with_jdk.sh`（shell 验收脚本，不是 Python 包的一部分）

**Interfaces:**
- Consumes: `build_license_claims`、`create_license_file`、`decrypt_signing_private_key`
- Produces: 命令行工具与验收脚本

- [ ] **Step 1: 写失败测试（纯函数部分）**

创建 `backend/tests/test_reissue_licenses.py`：

```python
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
```

在 `backend/app/` 下建 `scripts/__init__.py` 与 `backend/app/scripts/reissue_licenses.py`，
使 `from app.scripts.reissue_licenses import ...` 可导入；实际执行入口为 `python -m app.scripts.reissue_licenses`。

- [ ] **Step 2: 运行测试确认失败**

Run: `./venv/bin/python -m pytest tests/test_reissue_licenses.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'app.scripts'`

- [ ] **Step 3: 实现**

创建 `backend/app/scripts/__init__.py`（空文件）与 `backend/app/scripts/reissue_licenses.py`：

```python
"""把存量 v2 许可证重签为 v3 格式。

旧格式许可证的 Base64 与载荷键名下游无法解析，重签只改编码，不动任何业务字段。

用法：
    python -m app.scripts.reissue_licenses --dry-run
    python -m app.scripts.reissue_licenses --apply
"""
import argparse
import asyncio
import datetime
import sys

from sqlalchemy import select

from app.database import async_session_maker, init_db
from app.models import Certificate, CertificateSigningKey
from app.services.certificate_service import create_license_file
from app.services.license_claims import build_license_claims

LICENSE_VERSION_TARGET = 3
LICENSE_VERSION_SOURCE = 2


def _as_utc(value: datetime.datetime | None) -> datetime.datetime:
    """把数据库读回的时间规范为带时区的 UTC。

    SQLite 不保存时区，`DateTime(timezone=True)` 读回来的是 naive 值；而库里存的
    一律是 UTC。若直接交给 `astimezone()`，naive 值会按**本地时区**解释（UTC+8 下
    整体偏移 8 小时），签出的 issuedAt 就是错的。故此处显式按 UTC 贴标签。
    """
    if value is None:
        return datetime.datetime.now(datetime.timezone.utc)
    if value.tzinfo is None:
        return value.replace(tzinfo=datetime.timezone.utc)
    return value.astimezone(datetime.timezone.utc)


def needs_reissue(cert) -> bool:
    """仅处理 active 的 v2 证书；缺产品代码的留给人工处理，不猜。"""
    return (
        cert.status == "active"
        and cert.license_version == LICENSE_VERSION_SOURCE
        and bool((cert.product_code or "").strip())
    )


async def _run(apply: bool) -> int:
    # 只有真正回填时才允许触碰表结构。init_db() 会经 auto_migrate_columns() 用**裸 sqlite3**
    # 在硬编码路径上执行 ALTER TABLE 并自行 commit，绕过 SQLAlchemy session，因此
    # session.rollback() 撤不掉它 —— 若在 --dry-run 里调用，就会在操作员尚未批准前改写表结构，
    # 与 `--dry-run 只列出，不写库` 的承诺相悖。故 dry-run 完全跳过。
    if apply:
        await init_db()
    async with async_session_maker() as session:
        key = (
            await session.execute(
                select(CertificateSigningKey).where(CertificateSigningKey.is_active == True)
            )
        ).scalar_one_or_none()
        if not key:
            print("[ERROR] 未配置签发密钥，无法回填", file=sys.stderr)
            return 1

        certs = (await session.execute(select(Certificate))).scalars().all()
        targets = [c for c in certs if needs_reissue(c)]
        skipped = [
            c for c in certs
            if c.status == "active"
            and c.license_version == LICENSE_VERSION_SOURCE
            and not (c.product_code or "").strip()
        ]

        for c in skipped:
            print(f"[SKIP] {c.cert_serial or c.id} 缺少 product_code，需人工补全后重跑")

        if not targets:
            print(f"[INFO] 无需回填（共 {len(certs)} 张证书）")
            return 0

        for c in targets:
            claims = build_license_claims(c, key, _as_utc(c.issued_at or c.created_at))
            c.license_file = create_license_file(
                claims, key.fingerprint, key.encrypted_private_key
            )
            c.license_version = LICENSE_VERSION_TARGET
            print(f"[{'REISSUE' if apply else 'DRY-RUN'}] {c.cert_serial} {c.customer_name}")

        if apply:
            await session.commit()
            print(f"[DONE] 已重签 {len(targets)} 张证书")
        else:
            await session.rollback()
            print(f"[DONE] 试运行完成，将影响 {len(targets)} 张证书（未写库）")
        return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="重签存量许可证为 v3 格式")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--dry-run", action="store_true", help="只列出，不写库")
    group.add_argument("--apply", action="store_true", help="执行重签并写库")
    args = parser.parse_args()
    return asyncio.run(_run(apply=args.apply))


if __name__ == "__main__":
    raise SystemExit(main())
```

- [ ] **Step 4: 运行测试确认通过**

Run: `./venv/bin/python -m pytest tests/test_reissue_licenses.py -v`
Expected: 5 passed

- [ ] **Step 5: 试运行回填（不写库）**

先备份数据库，再试运行：

```bash
cp ../data/crm.db "../data/crm.db.bak-$(date +%Y%m%d-%H%M%S)"
./venv/bin/python -m app.scripts.reissue_licenses --dry-run
```
Expected: 列出 `SN-BD36571E10984AA2` 等 active v2 证书；缺 `product_code` 的以 `[SKIP]` 列出

- [ ] **Step 6: 真实 JDK 验收**

创建 `backend/scripts/verify_with_jdk.sh`（`LICENSE_CORE` 指向 `ofdconvert-license-core` 源码目录）：

```bash
#!/bin/bash
# 用真实 LicenseVerifier 验证一份 license.lic，退出码非 0 即失败。
set -euo pipefail

LICENSE_CORE="${LICENSE_CORE:-$HOME/.superset/worktrees/ofdrw/feat-standalone-server/ofdconvert-license-core}"
LICENSE_FILE="${1:?用法: verify_with_jdk.sh <license.lic> <public_key.pem>}"
PUBLIC_KEY="${2:?用法: verify_with_jdk.sh <license.lic> <public_key.pem>}"
WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT

CP="$LICENSE_CORE/target/classes"
for j in "$HOME"/.m2/repository/com/fasterxml/jackson/core/jackson-databind/*/jackson-databind-*.jar \
         "$HOME"/.m2/repository/com/fasterxml/jackson/core/jackson-core/*/jackson-core-*.jar \
         "$HOME"/.m2/repository/com/fasterxml/jackson/core/jackson-annotations/*/jackson-annotations-*.jar; do
  [ -e "$j" ] && CP="$CP:$(ls -1 $j | tail -1)"
done

cat > "$WORK/V.java" <<'JAVA'
import com.fasterxml.jackson.databind.ObjectMapper;
import org.ofdrw.license.LicenseVerifier;
import java.nio.file.*;
import java.security.KeyFactory;
import java.security.PublicKey;
import java.security.spec.X509EncodedKeySpec;
import java.time.Instant;
import java.util.Base64;

public class V {
  public static void main(String[] a) throws Exception {
    String body = Files.readString(Path.of(a[1]))
        .replaceAll("-----[^-]+-----", "").replaceAll("\\s", "");
    PublicKey key = KeyFactory.getInstance("RSA")
        .generatePublic(new X509EncodedKeySpec(Base64.getDecoder().decode(body)));
    var snapshot = new LicenseVerifier(new ObjectMapper())
        .verify(Files.readAllBytes(Path.of(a[0])), key, "UNUSED", Instant.now());
    System.out.println(snapshot);
  }
}
JAVA

java -cp "$CP" "$WORK/V.java" "$LICENSE_FILE" "$PUBLIC_KEY"
```

若 `LicenseRepository` 不存在，删除该 import 行——它仅为占位以防 IDE 报错，实际只用 `LicenseVerifier`。

运行：

```bash
chmod +x scripts/verify_with_jdk.sh
./scripts/verify_with_jdk.sh /tmp/reissued.lic /tmp/license_public_key.pem
```
Expected: 输出为**有效快照**（非 `invalid(...)`）。若打印 `INVALID_SIGNATURE` / `MALFORMED` / `PRODUCT_MISMATCH`，即为验收失败，回到 Task 2/4 修正。

- [ ] **Step 7: 正式回填（需用户批准，不由实现者执行）**

确认 Step 5、Step 6 通过后：

```bash
./venv/bin/python -m app.scripts.reissue_licenses --apply
```

> **执行约束：** `data/crm.db` 是用户的真实证书数据，`--apply` 会覆写已存储的 license_file。
> 这是对真实数据的写入，**由控制器在获得用户明确同意后才执行**，实现者只做 `--dry-run`。
> 执行前必须备份数据库（`cp ../data/crm.db ../data/crm.db.bak-$(date +%Y%m%d-%H%M%S)`）。

- [ ] **Step 8: 提交**

```bash
git add backend/app/scripts/ backend/scripts/verify_with_jdk.sh backend/tests/test_reissue_licenses.py
git commit -m "feat: reissue legacy v2 licenses in v3 format"
```

---

## 交付顺序与依赖

```
Task 1 ──> Task 2 ──┐
                    ├──> Task 4 ──┐
Task 3 ─────────────┘            ├──> Task 8
Task 3 ──> Task 5 ──> Task 6      │
                └───> Task 7 ─────┘
```

Task 1/2/3 可并行；Task 4 依赖 1、2、3；Task 5 依赖 3；Task 6/7 依赖 5；Task 8 依赖全部。

## 验收标准

1. `./venv/bin/python -m pytest tests/ -v` 全绿。
2. 新签发的 `license.lic` 经真实 `LicenseVerifier.verify()` 返回有效快照。
3. 永久证书（无 `expiresAt`）与限期证书两条路径均通过。
4. 回填后存量 active 证书的许可证同样通过 JDK 验收。
5. 签发工具的验证页对同一份文件显示「验证通过」。

## 未决事项

- 存量证书若无 `product_code`，回填会 `[SKIP]` 并列出，需人工补全后重跑。补全方式与取值由人工确定，脚本不猜。
