from pydantic_settings import BaseSettings
from typing import Optional
from pydantic import field_validator, model_validator
import os


class Settings(BaseSettings):
    """应用配置"""

    # 应用基础配置
    APP_NAME: str = "Pyxis管理系统"
    APP_VERSION: str = "1.0.0"
    DEBUG: bool = False

    # 数据库配置
    DATABASE_URL: str = "sqlite+aiosqlite:///./data/crm.db"

    # JWT 认证配置
    # SECRET_KEY 必须由环境变量提供；泄露或使用默认值会让攻击者伪造任意身份。
    SECRET_KEY: str = ""
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 120  # 2 小时
    REFRESH_TOKEN_EXPIRE_DAYS: int = 7

    # 登录限流（进程内）
    LOGIN_MAX_ATTEMPTS: int = 5
    LOGIN_MAX_ATTEMPTS_PER_IP: int = 50
    LOGIN_WINDOW_SECONDS: int = 900

    # 刷新令牌被重复使用后的宽限时间（容忍多标签页并发轮换）
    REFRESH_REUSE_GRACE_SECONDS: int = 60

    # 仅在反向代理之后部署时开启；否则代理头可被伪造以绕过限流
    TRUST_PROXY_HEADERS: bool = False

    # 文件上传配置
    # 使用相对路径，基于项目根目录
    UPLOAD_DIR: str = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(__file__))), "data", "uploads")
    MAX_UPLOAD_SIZE: int = 10 * 1024 * 1024  # 10MB

    # CORS 配置
    CORS_ORIGINS: list = [
        "http://localhost",
        "http://localhost:5173",
        "http://localhost:5174",
        "http://localhost:3000",
        "http://127.0.0.1:5173",
        "http://127.0.0.1:5174",
        "http://127.0.0.1:3000",
    ]

    # 公司信息（用于发票方向识别等）
    COMPANY_NAME: Optional[str] = None
    COMPANY_TAX_ID: Optional[str] = None

    # Webhook API Key (OpenClaw 调用时使用)
    WEBHOOK_API_KEY: Optional[str] = None

    @field_validator("DEBUG", mode="before")
    @classmethod
    def normalize_debug(cls, value):
        if isinstance(value, bool):
            return value
        if isinstance(value, str):
            normalized = value.strip().lower()
            if normalized in {"1", "true", "yes", "on", "debug"}:
                return True
            if normalized in {"0", "false", "no", "off", "release", ""}:
                return False
        return value

    @model_validator(mode="after")
    def validate_secret_key(self):
        """拒绝缺失、默认或过短的签名密钥，避免应用带病启动。"""
        secret = (self.SECRET_KEY or "").strip()
        if not secret:
            raise ValueError(
                "SECRET_KEY 未配置。请设置至少 32 位的随机密钥，例如："
                'python -c "import secrets; print(secrets.token_urlsafe(48))"'
            )
        if secret == "your-secret-key-change-in-production":
            raise ValueError("SECRET_KEY 仍是已泄露的默认值，必须更换为随机密钥")
        if len(secret) < 32:
            raise ValueError("SECRET_KEY 过短，必须至少 32 位")
        if self.ACCESS_TOKEN_EXPIRE_MINUTES > 240:
            raise ValueError("ACCESS_TOKEN_EXPIRE_MINUTES 不能超过 240 分钟（4 小时）")
        if self.REFRESH_TOKEN_EXPIRE_DAYS > 30:
            raise ValueError("REFRESH_TOKEN_EXPIRE_DAYS 不能超过 30 天")
        return self

    class Config:
        env_file = ".env"
        case_sensitive = True


settings = Settings()
