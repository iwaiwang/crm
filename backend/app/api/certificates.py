"""数字证书管理 API"""
import io
import json
import uuid
import zipfile
from datetime import date, datetime, timezone

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import Response, StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func, and_, or_
from sqlalchemy.orm import selectinload
from typing import Optional

from app.database import get_db
from app.models.certificate import Certificate
from app.models.certificate_signing_key import CertificateSigningKey
from app.models.customer import Customer
from app.models.setting import Setting
from app.models.user import User
from app.schemas.certificate import (
    CertificateCreate,
    CertificateReject,
    CertificateResponse,
    CertificateListResponse,
    CertificateProduct,
    SigningKeyStatus,
)
from app.schemas.setting import SettingKeys
from app.api.auth import require_menu_permission
from app.services.machine_codes import dump_machine_codes
from app.services.certificate_service import (
    LICENSE_ENVELOPE_VERSION,
    create_license_file,
    decrypt_private_key,
    import_signing_key_pair,
)
from app.services.license_claims import build_license_claims

router = APIRouter()


async def _get_setting_value(db: AsyncSession, key: str) -> Optional[str]:
    result = await db.execute(select(Setting.value).where(Setting.key == key))
    value = result.scalar_one_or_none()
    return value.strip() if isinstance(value, str) else value


async def _can_first_approve(db: AsyncSession, user: User) -> bool:
    if user.role == "admin":
        return True
    approver_id = await _get_setting_value(db, SettingKeys.CERT_FIRST_APPROVER_ID)
    return bool(approver_id and approver_id == user.id)


async def _can_second_approve(db: AsyncSession, user: User) -> bool:
    if user.role == "admin":
        return True
    approver_id = await _get_setting_value(db, SettingKeys.CERT_SECOND_APPROVER_ID)
    return bool(approver_id and approver_id == user.id)


def _cert_to_response(cert: Certificate, current_user: User) -> CertificateResponse:
    """将模型转换为响应，计算 can_approve / can_final_approve"""
    customer_name = cert.customer_name or ""
    applicant_name = ""
    approver_name = ""
    final_approver_name = ""
    if not customer_name and cert.customer:
        customer_name = cert.customer.name
    if cert.applicant:
        applicant_name = cert.applicant.username
    if cert.approver:
        approver_name = cert.approver.username
    if cert.final_approver:
        final_approver_name = cert.final_approver.username

    is_admin = current_user.role == "admin"
    return CertificateResponse(
        id=cert.id,
        cert_serial=cert.cert_serial,
        customer_id=cert.customer_id,
        customer_name=customer_name,
        product_name=cert.product_name,
        product_code=cert.product_code,
        start_date=cert.start_date,
        end_date=cert.end_date,
        is_permanent=bool(cert.is_permanent),
        status=cert.status,
        applicant_id=cert.applicant_id,
        applicant_name=applicant_name,
        approver_id=cert.approver_id,
        approver_name=approver_name,
        final_approver_id=cert.final_approver_id,
        final_approver_name=final_approver_name,
        reject_reason=cert.reject_reason,
        issued_at=cert.issued_at,
        expires_at=cert.expires_at,
        revoked_at=cert.revoked_at,
        license_version=cert.license_version,
        signing_key_fingerprint=cert.signing_key_fingerprint,
        can_approve=is_admin and cert.status == "pending",
        can_final_approve=is_admin and cert.status == "approved",
        created_at=cert.created_at,
        updated_at=cert.updated_at,
    )


@router.get("", response_model=CertificateListResponse)
async def get_certificates(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    status: Optional[str] = None,
    search: Optional[str] = None,
    product_name: Optional[str] = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_menu_permission("certificates")),
):
    """获取证书列表"""
    query = select(Certificate).options(
        selectinload(Certificate.customer),
        selectinload(Certificate.applicant),
        selectinload(Certificate.approver),
        selectinload(Certificate.final_approver),
    )
    count_q = select(func.count()).select_from(Certificate)

    if status:
        if status == "expiring_soon":
            thirty_days = date.today().replace(day=min(date.today().day + 30, 28))
            query = query.where(
                and_(Certificate.status == "active", Certificate.end_date <= thirty_days, Certificate.end_date >= date.today())
            )
            count_q = count_q.where(
                and_(Certificate.status == "active", Certificate.end_date <= thirty_days, Certificate.end_date >= date.today())
            )
        else:
            query = query.where(Certificate.status == status)
            count_q = count_q.where(Certificate.status == status)

    if search:
        subq = select(Customer.id).where(Customer.name.contains(search))
        result = await db.execute(subq)
        customer_ids = [r[0] for r in result.all()]
        conditions = [Certificate.customer_name.contains(search)]
        if customer_ids:
            conditions.append(Certificate.customer_id.in_(customer_ids))
        query = query.where(or_(*conditions))
        count_q = count_q.where(or_(*conditions))

    if product_name:
        query = query.where(Certificate.product_name == product_name)
        count_q = count_q.where(Certificate.product_name == product_name)

    total_result = await db.execute(count_q)
    total = total_result.scalar()

    query = query.order_by(Certificate.created_at.desc())
    query = query.offset((page - 1) * page_size).limit(page_size)

    result = await db.execute(query)
    certificates = result.scalars().all()

    items = [_cert_to_response(c, current_user) for c in certificates]
    return CertificateListResponse(total=total, items=items)


@router.get("/products", response_model=list[CertificateProduct])
async def get_certificate_products(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_menu_permission("certificates")),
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


def _require_admin(user: User) -> None:
    if user.role != "admin":
        raise HTTPException(status_code=403, detail="仅管理员可管理许可证签发密钥")


async def _get_active_signing_key(db: AsyncSession) -> Optional[CertificateSigningKey]:
    result = await db.execute(
        select(CertificateSigningKey)
        .where(CertificateSigningKey.is_active == True)
        .order_by(CertificateSigningKey.imported_at.desc())
        .limit(1)
    )
    return result.scalar_one_or_none()


def _signing_key_status(key: Optional[CertificateSigningKey]) -> SigningKeyStatus:
    if not key:
        return SigningKeyStatus(configured=False)
    return SigningKeyStatus(
        configured=True,
        id=key.id,
        name=key.name,
        algorithm=key.algorithm,
        fingerprint=key.fingerprint,
        imported_at=key.imported_at,
    )


@router.get("/signing-key/status", response_model=SigningKeyStatus)
async def get_signing_key_status(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_menu_permission("certificates")),
):
    _require_admin(current_user)
    return _signing_key_status(await _get_active_signing_key(db))


@router.post("/signing-key/import", response_model=SigningKeyStatus)
async def import_certificate_signing_key(
    private_key: UploadFile = File(...),
    public_key: UploadFile = File(...),
    private_key_password: str = Form(""),
    replace_existing: bool = Form(False),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_menu_permission("certificates")),
):
    """管理员导入固定 RSA 密钥对。接口永不返回私钥内容。"""
    _require_admin(current_user)
    private_bytes = await private_key.read()
    public_bytes = await public_key.read()
    if len(private_bytes) > 64 * 1024 or len(public_bytes) > 64 * 1024:
        raise HTTPException(status_code=400, detail="密钥文件不能超过 64KB")

    active_result = await db.execute(
        select(CertificateSigningKey).where(CertificateSigningKey.is_active == True)
    )
    active_keys = list(active_result.scalars().all())
    if active_keys and not replace_existing:
        raise HTTPException(status_code=409, detail="系统已配置签发密钥；如需更换，请确认替换现有密钥")

    try:
        parsed = import_signing_key_pair(
            private_bytes,
            public_bytes,
            private_key_password or None,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    now = datetime.now(timezone.utc)
    result = await db.execute(
        select(CertificateSigningKey).where(
            CertificateSigningKey.fingerprint == parsed["fingerprint"]
        )
    )
    key = result.scalar_one_or_none()

    for active_key in active_keys:
        active_key.is_active = False
        active_key.retired_at = now

    if key:
        key.public_key_pem = parsed["public_key_pem"]
        key.encrypted_private_key = parsed["encrypted_private_key"]
        key.algorithm = parsed["algorithm"]
        key.imported_by_id = current_user.id
        key.imported_at = now
        key.retired_at = None
        key.is_active = True
    else:
        key = CertificateSigningKey(
            algorithm=parsed["algorithm"],
            public_key_pem=parsed["public_key_pem"],
            encrypted_private_key=parsed["encrypted_private_key"],
            fingerprint=parsed["fingerprint"],
            imported_by_id=current_user.id,
            is_active=True,
        )
        db.add(key)

    await db.commit()
    await db.refresh(key)
    return _signing_key_status(key)


@router.get("/signing-key/public-key")
async def download_signing_public_key(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_menu_permission("certificates")),
):
    _require_admin(current_user)
    key = await _get_active_signing_key(db)
    if not key:
        raise HTTPException(status_code=404, detail="尚未配置签发密钥")
    return Response(
        content=key.public_key_pem,
        media_type="application/x-pem-file",
        headers={"Content-Disposition": 'attachment; filename="license_public_key.pem"'},
    )


@router.post("", response_model=CertificateResponse)
async def create_certificate(
    data: CertificateCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_menu_permission("certificates")),
):
    """申请证书 (status=pending)"""
    from datetime import timedelta

    customer = None
    if data.customer_id:
        customer_result = await db.execute(select(Customer).where(Customer.id == data.customer_id))
        customer = customer_result.scalar_one_or_none()
        if not customer:
            raise HTTPException(status_code=400, detail="关联的医院客户不存在")

    customer_name = customer.name if customer else data.customer_name
    if data.is_permanent:
        end_date = date(9999, 12, 31)
    else:
        start = data.start_date
        end_month = start.month + data.duration_months
        end_year = start.year + (end_month - 1) // 12
        end_month = ((end_month - 1) % 12) + 1
        end_day = min(start.day, 28)
        end_date = date(end_year, end_month, end_day)

    # 归一化并白名单校验：库里只允许 NULL（不绑定）或 'strict'。
    # 空串与 'none' 一律落成 NULL —— 它们语义相同，但库里只保留一种表示，
    # 避免出现「哪个假值才算不绑」的歧义。
    machine_binding = (data.machine_binding or "").strip().lower()
    if machine_binding in ("", "none"):
        machine_binding = None
    elif machine_binding != "strict":
        raise HTTPException(status_code=400, detail="绑定方式只能是「不绑定」或「严格绑定」")

    cert = Certificate(
        customer_id=customer.id if customer else None,
        customer_name=customer_name,
        product_name=data.product_name,
        product_code=data.product_code,
        machine_binding=machine_binding,
        machine_codes=dump_machine_codes(data.machine_codes),
        start_date=data.start_date,
        end_date=end_date,
        is_permanent=data.is_permanent,
        status="pending",
        applicant_id=current_user.id,
    )
    db.add(cert)
    await db.commit()
    await db.refresh(cert)
    result = await db.execute(
        select(Certificate).where(Certificate.id == cert.id).options(
            selectinload(Certificate.customer),
            selectinload(Certificate.applicant),
            selectinload(Certificate.approver),
            selectinload(Certificate.final_approver),
        )
    )
    cert = result.scalar_one()
    return _cert_to_response(cert, current_user)


@router.get("/{cert_id}", response_model=CertificateResponse)
async def get_certificate(
    cert_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_menu_permission("certificates")),
):
    """获取证书详情"""
    result = await db.execute(
        select(Certificate).where(Certificate.id == cert_id).options(
            selectinload(Certificate.customer),
            selectinload(Certificate.applicant),
            selectinload(Certificate.approver),
            selectinload(Certificate.final_approver),
        )
    )
    cert = result.scalar_one_or_none()
    if not cert:
        raise HTTPException(status_code=404, detail="证书不存在")
    return _cert_to_response(cert, current_user)


@router.post("/{cert_id}/approve", response_model=CertificateResponse)
async def approve_certificate(
    cert_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_menu_permission("certificates")),
):
    """审批证书 (两级审批: pending→approved→active+cert gen)"""

    result = await db.execute(
        select(Certificate).where(Certificate.id == cert_id).options(
            selectinload(Certificate.customer),
            selectinload(Certificate.applicant),
            selectinload(Certificate.approver),
            selectinload(Certificate.final_approver),
        )
    )
    cert = result.scalar_one_or_none()
    if not cert:
        raise HTTPException(status_code=404, detail="证书不存在")

    if cert.status == "pending":
        if not await _can_first_approve(db, current_user):
            raise HTTPException(status_code=403, detail="无一级审批权限")
        cert.status = "approved"
        cert.approver_id = current_user.id
        await db.commit()
        await db.refresh(cert)
        return _cert_to_response(cert, current_user)

    elif cert.status == "approved":
        if not await _can_second_approve(db, current_user):
            raise HTTPException(status_code=403, detail="无二级审批权限")

        signing_key = await _get_active_signing_key(db)
        if not signing_key:
            raise HTTPException(status_code=400, detail="尚未配置签发密钥，请管理员先在系统设置中导入 RSA 密钥对")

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
        cert.license_version = LICENSE_ENVELOPE_VERSION
        cert.signing_key_id = signing_key.id
        cert.signing_key_fingerprint = signing_key.fingerprint
        cert.certificate_pem = None
        cert.private_key_pem = None
        cert.status = "active"
        cert.final_approver_id = current_user.id
        cert.issued_at = issued_at
        cert.expires_at = None if cert.is_permanent else datetime.combine(cert.end_date, datetime.max.time())
        await db.commit()
        await db.refresh(cert)
        return _cert_to_response(cert, current_user)

    else:
        raise HTTPException(status_code=400, detail=f"当前状态 {cert.status} 不允许审批")


@router.post("/{cert_id}/reject", response_model=CertificateResponse)
async def reject_certificate(
    cert_id: str,
    data: CertificateReject,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_menu_permission("certificates")),
):
    """驳回证书申请"""
    if not await _can_first_approve(db, current_user) and not await _can_second_approve(db, current_user):
        raise HTTPException(status_code=403, detail="无审批权限，无法驳回")

    result = await db.execute(
        select(Certificate).where(Certificate.id == cert_id).options(
            selectinload(Certificate.customer),
            selectinload(Certificate.applicant),
            selectinload(Certificate.approver),
            selectinload(Certificate.final_approver),
        )
    )
    cert = result.scalar_one_or_none()
    if not cert:
        raise HTTPException(status_code=404, detail="证书不存在")
    if cert.status not in ("pending", "approved"):
        raise HTTPException(status_code=400, detail=f"当前状态 {cert.status} 不允许驳回")

    cert.status = "rejected"
    cert.reject_reason = data.reason
    await db.commit()
    await db.refresh(cert)
    return _cert_to_response(cert, current_user)


@router.post("/{cert_id}/revoke", response_model=CertificateResponse)
async def revoke_certificate(
    cert_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_menu_permission("certificates")),
):
    """吊销证书"""
    if not await _can_first_approve(db, current_user) and not await _can_second_approve(db, current_user):
        if current_user.role != "admin":
            raise HTTPException(status_code=403, detail="无审批权限，无法吊销")

    result = await db.execute(
        select(Certificate).where(Certificate.id == cert_id).options(
            selectinload(Certificate.customer),
            selectinload(Certificate.applicant),
            selectinload(Certificate.approver),
            selectinload(Certificate.final_approver),
        )
    )
    cert = result.scalar_one_or_none()
    if not cert:
        raise HTTPException(status_code=404, detail="证书不存在")
    if cert.status != "active":
        raise HTTPException(status_code=400, detail="只能吊销已签发的证书")

    cert.status = "revoked"
    cert.revoked_at = datetime.utcnow()
    await db.commit()
    await db.refresh(cert)
    return _cert_to_response(cert, current_user)


@router.post("/{cert_id}/renew", response_model=CertificateResponse)
async def renew_certificate(
    cert_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_menu_permission("certificates")),
):
    """续期证书 (创建新的 pending 记录)"""
    result = await db.execute(
        select(Certificate).where(Certificate.id == cert_id).options(
            selectinload(Certificate.customer),
            selectinload(Certificate.applicant),
            selectinload(Certificate.approver),
            selectinload(Certificate.final_approver),
        )
    )
    old = result.scalar_one_or_none()
    if not old:
        raise HTTPException(status_code=404, detail="证书不存在")
    if old.status not in ("expired", "active"):
        raise HTTPException(status_code=400, detail="只能续期已过期或已签发的证书")
    if old.is_permanent:
        raise HTTPException(status_code=400, detail="永久有效的许可证无需续期")

    delta = old.end_date - old.start_date
    new_start = old.end_date
    new_end = new_start + delta
    cert = Certificate(
        customer_id=old.customer_id,
        customer_name=old.customer_name,
        product_name=old.product_name,
        product_code=old.product_code,
        machine_binding=old.machine_binding,
        machine_codes=old.machine_codes,
        start_date=new_start,
        end_date=new_end,
        status="pending",
        applicant_id=current_user.id,
    )
    db.add(cert)
    await db.commit()
    await db.refresh(cert)
    result2 = await db.execute(
        select(Certificate).where(Certificate.id == cert.id).options(
            selectinload(Certificate.customer),
            selectinload(Certificate.applicant),
            selectinload(Certificate.approver),
            selectinload(Certificate.final_approver),
        )
    )
    cert = result2.scalar_one()
    return _cert_to_response(cert, current_user)


@router.get("/{cert_id}/download")
async def download_certificate(
    cert_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_menu_permission("certificates")),
):
    """下载新版 license.lic；旧记录在迁移期内仍可下载原 ZIP。"""
    result = await db.execute(
        select(Certificate).where(Certificate.id == cert_id).options(
            selectinload(Certificate.customer),
            selectinload(Certificate.applicant),
            selectinload(Certificate.approver),
            selectinload(Certificate.final_approver),
        )
    )
    cert = result.scalar_one_or_none()
    if not cert:
        raise HTTPException(status_code=404, detail="证书不存在")
    if cert.status != "active":
        raise HTTPException(status_code=400, detail="只能下载已签发的证书")
    if cert.license_file:
        return Response(
            content=cert.license_file.encode("utf-8"),
            media_type="application/octet-stream",
            headers={"Content-Disposition": 'attachment; filename="license.lic"'},
        )

    if not cert.private_key_pem or not cert.certificate_pem:
        raise HTTPException(status_code=400, detail="许可证文件不完整")

    try:
        key_pem = decrypt_private_key(cert.private_key_pem)
    except Exception:
        raise HTTPException(status_code=500, detail="私钥解密失败")

    zip_buffer = io.BytesIO()
    with zipfile.ZipFile(zip_buffer, "w", zipfile.ZIP_DEFLATED) as zf:
        safe_name = cert.customer_name or (cert.customer.name if cert.customer else "certificate")
        safe_product = cert.product_name.replace("/", "_")
        zf.writestr(f"{safe_name}_{safe_product}_certificate.pem", cert.certificate_pem)
        zf.writestr(f"{safe_name}_{safe_product}_private_key.pem", key_pem)

    zip_buffer.seek(0)
    filename = f"certificate_{cert.cert_serial}.zip"
    return StreamingResponse(
        zip_buffer,
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
