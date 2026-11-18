"""写操作审计日志模型"""
from sqlalchemy import Column, DateTime, Integer, String
from sqlalchemy.sql import func

from app.database import Base


class AuditLog(Base):
    __tablename__ = "audit_logs"

    id = Column(Integer, primary_key=True, autoincrement=True)
    created_at = Column(DateTime, server_default=func.now(), index=True)
    user_id = Column(String(36), nullable=True, index=True)
    username = Column(String(50), nullable=True)
    ip_address = Column(String(64), nullable=True)
    method = Column(String(10), nullable=False)
    path = Column(String(500), nullable=False)
    resource_type = Column(String(50), nullable=True)
    resource_id = Column(String(100), nullable=True)
    status_code = Column(Integer, nullable=True)
    duration_ms = Column(Integer, nullable=True)
    user_agent = Column(String(255), nullable=True)
