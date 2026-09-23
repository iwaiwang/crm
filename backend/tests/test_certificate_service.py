import base64
import datetime
import json

import pytest
from fastapi import HTTPException
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.api.certificates import approve_certificate, create_certificate, renew_certificate
from app.database import Base
from app.models import Certificate, CertificateSigningKey, Customer, User
from app.schemas.certificate import CertificateCreate
from app.services import certificate_service


def _pem_pair(password: bytes | None = None):
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    encryption = (
        serialization.BestAvailableEncryption(password)
        if password
        else serialization.NoEncryption()
    )
    private_pem = private_key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        encryption,
    )
    public_pem = private_key.public_key().public_bytes(
        serialization.Encoding.PEM,
        serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    return private_pem, public_pem


@pytest.fixture(autouse=True)
def fixed_encryption_key(monkeypatch):
    monkeypatch.setattr(certificate_service, "_ENCRYPTION_KEY", b"T" * 32)


def test_import_sign_and_verify_license():
    private_pem, public_pem = _pem_pair(password=b"secret")
    imported = certificate_service.import_signing_key_pair(
        private_pem, public_pem, password="secret"
    )
    payload = {
        "serial": "SN-TEST",
        "customer_name": "测试医院",
        "product_name": "测试产品",
        "not_before": "2026-01-01",
        "not_after": "2027-01-01",
    }

    license_content = certificate_service.create_license_file(
        payload, imported["fingerprint"], imported["encrypted_private_key"]
    )

    assert certificate_service.verify_license_file(
        license_content, imported["public_key_pem"]
    ) == payload
    document = json.loads(license_content)
    assert document["format"] == "pyxis-license"
    assert document["version"] == 3
    assert document["algorithm"] == "RS256"


def test_rejects_mismatched_key_pair():
    private_pem, _ = _pem_pair()
    _, other_public_pem = _pem_pair()

    with pytest.raises(ValueError, match="不匹配"):
        certificate_service.import_signing_key_pair(private_pem, other_public_pem)


def test_rejects_tampered_payload():
    private_pem, public_pem = _pem_pair()
    imported = certificate_service.import_signing_key_pair(private_pem, public_pem)
    license_content = certificate_service.create_license_file(
        {"serial": "SN-TEST", "product_name": "产品A"},
        imported["fingerprint"],
        imported["encrypted_private_key"],
    )
    document = json.loads(license_content)
    payload = json.loads(base64.b64decode(document["payload"]).decode("utf-8"))
    payload["product_name"] = "被篡改的产品"
    document["payload"] = base64.b64encode(
        json.dumps(payload, ensure_ascii=False).encode("utf-8")
    ).decode("ascii")

    with pytest.raises(ValueError, match="签名无效"):
        certificate_service.verify_license_file(
            json.dumps(document, ensure_ascii=False), imported["public_key_pem"]
        )


@pytest.mark.asyncio
async def test_final_approval_uses_active_fixed_signing_key():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)

    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    private_pem, public_pem = _pem_pair()
    imported = certificate_service.import_signing_key_pair(private_pem, public_pem)

    async with session_factory() as session:
        admin = User(
            username="license-admin",
            email="license-admin@example.com",
            password_hash="not-used",
            role="admin",
            is_active=True,
        )
        customer = Customer(name="测试医院")
        session.add_all([admin, customer])
        await session.flush()
        signing_key = CertificateSigningKey(
            algorithm="RS256",
            public_key_pem=imported["public_key_pem"],
            encrypted_private_key=imported["encrypted_private_key"],
            fingerprint=imported["fingerprint"],
            imported_by_id=admin.id,
            is_active=True,
        )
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
        session.add_all([signing_key, certificate])
        await session.commit()

        response = await approve_certificate(certificate.id, session, admin)
        stored = (
            await session.execute(select(Certificate).where(Certificate.id == certificate.id))
        ).scalar_one()

        assert response.license_version == 3
        assert response.product_code == "ofdconvert-standalone"
        assert stored.private_key_pem is None
        assert stored.certificate_pem is None
        payload = certificate_service.verify_license_file(
            stored.license_file, imported["public_key_pem"]
        )
        assert payload["product"] == "ofdconvert-standalone"
        assert payload["customerName"] == "测试医院"

    await engine.dispose()


@pytest.mark.asyncio
async def test_approval_signs_strict_bound_certificate_from_stored_machine_codes():
    """签发路径必须把库里读出的 machine_codes 写进签名载荷。

    既有的绑定断言只覆盖 build_license_claims（喂手写 SimpleNamespace）；
    这里让证书的 machine_codes 真正落库、再经 approve_certificate 读出签发，
    守住 create/save → DB 行 → 签发 的整条链路。
    """
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)

    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    private_pem, public_pem = _pem_pair()
    imported = certificate_service.import_signing_key_pair(private_pem, public_pem)

    async with session_factory() as session:
        admin = User(
            username="strict-admin",
            email="strict-admin@example.com",
            password_hash="x",
            role="admin",
            is_active=True,
        )
        customer = Customer(name="测试医院")
        session.add_all([admin, customer])
        await session.flush()
        signing_key = CertificateSigningKey(
            algorithm="RS256",
            public_key_pem=imported["public_key_pem"],
            encrypted_private_key=imported["encrypted_private_key"],
            fingerprint=imported["fingerprint"],
            imported_by_id=admin.id,
            is_active=True,
        )
        certificate = Certificate(
            customer_id=customer.id,
            customer_name="测试医院",
            product_name="病案系统",
            product_code="ofdconvert-standalone",
            machine_binding="strict",
            machine_codes='["ABC123"]',
            start_date=datetime.date(2026, 1, 1),
            end_date=datetime.date(2027, 1, 1),
            status="approved",
            applicant_id=admin.id,
        )
        session.add_all([signing_key, certificate])
        await session.commit()

        response = await approve_certificate(certificate.id, session, admin)
        stored = (
            await session.execute(select(Certificate).where(Certificate.id == certificate.id))
        ).scalar_one()

        assert response.license_version == 3
        assert stored.license_file
        document = json.loads(stored.license_file)
        payload = json.loads(certificate_service.decode_license_field(document["payload"]))
        assert payload["machineBinding"] == "strict"
        assert payload["machineCodes"] == ["ABC123"]

    await engine.dispose()


@pytest.mark.asyncio
async def test_approval_rejects_strict_binding_without_machine_codes():
    """严格绑定却缺机器码时，签发必须以 400 拒绝，且不落下半成品 license_file。"""
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)

    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    private_pem, public_pem = _pem_pair()
    imported = certificate_service.import_signing_key_pair(private_pem, public_pem)

    async with session_factory() as session:
        admin = User(
            username="strict-none-admin",
            email="strict-none-admin@example.com",
            password_hash="x",
            role="admin",
            is_active=True,
        )
        customer = Customer(name="测试医院")
        session.add_all([admin, customer])
        await session.flush()
        signing_key = CertificateSigningKey(
            algorithm="RS256",
            public_key_pem=imported["public_key_pem"],
            encrypted_private_key=imported["encrypted_private_key"],
            fingerprint=imported["fingerprint"],
            imported_by_id=admin.id,
            is_active=True,
        )
        certificate = Certificate(
            customer_id=customer.id,
            customer_name="测试医院",
            product_name="病案系统",
            product_code="ofdconvert-standalone",
            machine_binding="strict",
            machine_codes=None,
            start_date=datetime.date(2026, 1, 1),
            end_date=datetime.date(2027, 1, 1),
            status="approved",
            applicant_id=admin.id,
        )
        session.add_all([signing_key, certificate])
        await session.commit()
        cert_id = certificate.id

        with pytest.raises(HTTPException) as excinfo:
            await approve_certificate(cert_id, session, admin)
        assert excinfo.value.status_code == 400

        session.expire_all()
        stored = (
            await session.execute(select(Certificate).where(Certificate.id == cert_id))
        ).scalar_one()
        assert stored.license_file is None

    await engine.dispose()


@pytest.mark.asyncio
async def test_renewal_preserves_product_code():
    """续期必须继承 product_code，否则续期证书签发时会被 build_license_claims 拒绝。"""
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)

    session_factory = async_sessionmaker(engine, expire_on_commit=False)

    async with session_factory() as session:
        admin = User(
            username="renew-admin",
            email="renew-admin@example.com",
            password_hash="not-used",
            role="admin",
            is_active=True,
        )
        customer = Customer(name="测试医院")
        session.add_all([admin, customer])
        await session.flush()
        old = Certificate(
            customer_id=customer.id,
            customer_name="测试医院",
            product_name="病案系统",
            product_code="ofdconvert-standalone",
            start_date=datetime.date(2026, 1, 1),
            end_date=datetime.date(2027, 1, 1),
            is_permanent=False,
            status="active",
            applicant_id=admin.id,
        )
        session.add(old)
        await session.commit()

        response = await renew_certificate(old.id, session, admin)
        stored = (
            await session.execute(select(Certificate).where(Certificate.id == response.id))
        ).scalar_one()

        assert response.product_code == "ofdconvert-standalone"
        assert stored.product_code == "ofdconvert-standalone"
        assert stored.status == "pending"

    await engine.dispose()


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


@pytest.mark.asyncio
@pytest.mark.parametrize("requested", ["", "none", "NONE", "  None  ", None])
async def test_create_normalizes_no_binding_to_null(requested):
    """「不绑定」在库里只允许一种表示：NULL。

    空串与 'none' 语义相同，必须在入库前折成 None，否则库里会出现第二种
    「不绑定」的写法，下游判断该绑没绑时就有了歧义。
    """
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)

    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    async with session_factory() as session:
        admin = User(
            username="create-mb-admin",
            email="create-mb@example.com",
            password_hash="x",
            role="admin",
            is_active=True,
        )
        session.add(admin)
        await session.flush()

        data = CertificateCreate(
            customer_name="测试医院",
            product_name="无纸化病案归档",
            product_code="ofdconvert-standalone",
            machine_binding=requested,
            machine_codes=[],
            start_date=datetime.date(2026, 1, 1),
        )
        response = await create_certificate(data, session, admin)
        stored = (
            await session.execute(select(Certificate).where(Certificate.id == response.id))
        ).scalar_one()

        assert stored.machine_binding is None
        assert stored.machine_codes is None

    await engine.dispose()


@pytest.mark.asyncio
async def test_create_persists_strict_binding_and_dumps_codes():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)

    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    async with session_factory() as session:
        admin = User(
            username="create-strict-admin",
            email="create-strict@example.com",
            password_hash="x",
            role="admin",
            is_active=True,
        )
        session.add(admin)
        await session.flush()

        data = CertificateCreate(
            customer_name="测试医院",
            product_name="无纸化病案归档",
            product_code="ofdconvert-standalone",
            machine_binding=" Strict ",
            machine_codes=["ABC123", "abc123", "  "],
            start_date=datetime.date(2026, 1, 1),
        )
        response = await create_certificate(data, session, admin)
        stored = (
            await session.execute(select(Certificate).where(Certificate.id == response.id))
        ).scalar_one()

        assert stored.machine_binding == "strict"
        # 去重忽略大小写、丢空项，保留首次出现的写法
        assert stored.machine_codes == '["ABC123"]'

    await engine.dispose()


@pytest.mark.asyncio
async def test_create_rejects_unknown_binding_value():
    """未知绑定方式在申请阶段就以 400 暴露，而不是拖到签发阶段。"""
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)

    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    async with session_factory() as session:
        admin = User(
            username="create-bad-admin",
            email="create-bad@example.com",
            password_hash="x",
            role="admin",
            is_active=True,
        )
        session.add(admin)
        await session.flush()

        data = CertificateCreate(
            customer_name="测试医院",
            product_name="无纸化病案归档",
            product_code="ofdconvert-standalone",
            machine_binding="loose",
            machine_codes=["ABC123"],
            start_date=datetime.date(2026, 1, 1),
        )
        with pytest.raises(HTTPException) as excinfo:
            await create_certificate(data, session, admin)

        assert excinfo.value.status_code == 400

    await engine.dispose()
