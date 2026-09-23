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
