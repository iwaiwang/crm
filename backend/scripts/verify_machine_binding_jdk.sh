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
