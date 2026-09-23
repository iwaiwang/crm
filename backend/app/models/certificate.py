"""数字证书模型"""
from sqlalchemy import Boolean, Column, String, DateTime, Text, Date, ForeignKey, Integer
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func
import uuid

from app.database import Base


class Certificate(Base):
    __tablename__ = "certificates"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    cert_serial = Column(String(40), unique=True, nullable=True, comment="许可证序列号")
    customer_id = Column(String(36), ForeignKey("customers.id"), nullable=True, comment="关联医院客户ID（可选）")
    customer_name = Column(String(200), nullable=False, comment="证书上的医院名称")
    product_name = Column(String(200), nullable=False, comment="软件产品名称")
    product_code = Column(String(50), nullable=True, comment="下游产品代码，用于许可证 product 字段")
    machine_binding = Column(String(20), nullable=True, comment="机器绑定方式：NULL=不绑定，strict=严格绑定")
    machine_codes = Column(Text, nullable=True, comment="签发时快照的机器码 JSON 数组")
    start_date = Column(Date, nullable=False, comment="有效期开始")
    end_date = Column(Date, nullable=False, comment="有效期结束")
    is_permanent = Column(Boolean, nullable=False, default=False, comment="是否永久有效")
    status = Column(
        String(20),
        default="pending",
        comment="状态: pending|approved|rejected|active|expired|revoked",
    )
    applicant_id = Column(String(36), ForeignKey("users.id"), nullable=False, comment="申请人ID")
    approver_id = Column(String(36), ForeignKey("users.id"), nullable=True, comment="一级审批人ID")
    final_approver_id = Column(String(36), ForeignKey("users.id"), nullable=True, comment="二级审批人ID")
    reject_reason = Column(Text, nullable=True, comment="驳回原因")
    certificate_pem = Column(Text, nullable=True, comment="旧版 X.509 证书 PEM")
    private_key_pem = Column(Text, nullable=True, comment="旧版 RSA 私钥 PEM（仅用于迁移兼容）")
    license_version = Column(Integer, nullable=True, comment="许可证信封格式版本；当前签发的证书写 3，旧记录可能为 2")
    license_file = Column(Text, nullable=True, comment="签名后的 license.lic JSON 内容")
    signing_key_id = Column(String(36), nullable=True, comment="签发该许可证的密钥 ID")
    signing_key_fingerprint = Column(String(120), nullable=True, comment="签发公钥 SHA-256 指纹")
    issued_at = Column(DateTime(timezone=True), nullable=True, comment="签发时间")
    expires_at = Column(DateTime(timezone=True), nullable=True, comment="过期时间")
    revoked_at = Column(DateTime(timezone=True), nullable=True, comment="吊销时间")
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    # 关联关系
    customer = relationship("Customer", back_populates="certificates")
    applicant = relationship("User", foreign_keys=[applicant_id])
    approver = relationship("User", foreign_keys=[approver_id])
    final_approver = relationship("User", foreign_keys=[final_approver_id])

    def __repr__(self):
        return f"<Certificate {self.cert_serial or 'pending'} - {self.product_name}>"
