"""用户模型"""
from sqlalchemy import Column, String, DateTime, Enum as SQLEnum, Boolean, Integer, Text
from sqlalchemy.sql import func
import uuid

from app.database import Base


class User(Base):
    __tablename__ = "users"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    username = Column(String(50), unique=True, nullable=False, index=True)
    email = Column(String(100), unique=True, comment="邮箱")
    password_hash = Column(String(255), nullable=False)
    avatar = Column(String(500), comment="头像 URL")
    role = Column(
        SQLEnum("admin", "user", name="user_role"),
        default="user",
        comment="角色",
    )
    is_active = Column(Boolean, default=True, comment="是否启用")
    login_failure_count = Column(Integer, default=0)
    login_locked_at = Column(DateTime)
    login_locked_until = Column(DateTime)
    menu_permissions = Column(Text, default="[]", comment="菜单权限 JSON 数组")
    totp_secret = Column(String(32), nullable=True, comment="TOTP 密钥 (base32)")
    totp_enabled = Column(Boolean, default=False, comment="是否已开启两步验证")
    token_version = Column(
        Integer,
        nullable=False,
        default=0,
        server_default="0",
        comment="令牌版本，修改密码时递增以吊销旧访问令牌",
    )
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    def __repr__(self):
        return f"<User {self.username}>"
