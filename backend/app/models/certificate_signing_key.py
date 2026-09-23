"""CRM 许可证签发密钥模型。"""
import uuid

from sqlalchemy import Boolean, Column, DateTime, ForeignKey, String, Text
from sqlalchemy.sql import func

from app.database import Base


class CertificateSigningKey(Base):
    __tablename__ = "certificate_signing_keys"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    name = Column(String(100), nullable=False, default="CRM 许可证签发密钥")
    algorithm = Column(String(30), nullable=False, default="RS256")
    public_key_pem = Column(Text, nullable=False)
    encrypted_private_key = Column(Text, nullable=False)
    fingerprint = Column(String(120), nullable=False, unique=True)
    is_active = Column(Boolean, nullable=False, default=True)
    imported_by_id = Column(String(36), ForeignKey("users.id"), nullable=False)
    imported_at = Column(DateTime(timezone=True), server_default=func.now())
    retired_at = Column(DateTime(timezone=True), nullable=True)

    def __repr__(self):
        return f"<CertificateSigningKey {self.fingerprint} active={self.is_active}>"
