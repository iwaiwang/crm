"""刷新令牌的签发、查找与吊销。

数据库只保存 SHA-256 哈希；原始令牌只在签发时返回给客户端一次。
"""
import hashlib
import secrets
import uuid
from datetime import datetime, timedelta

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.models.refresh_token import RefreshToken


def hash_refresh_token(raw: str) -> str:
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


async def issue_refresh_token(
    db: AsyncSession,
    user_id: str,
    ip_address: str | None = None,
    user_agent: str | None = None,
) -> str:
    raw = secrets.token_urlsafe(48)
    db.add(
        RefreshToken(
            id=str(uuid.uuid4()),
            user_id=user_id,
            token_hash=hash_refresh_token(raw),
            expires_at=datetime.utcnow()
            + timedelta(days=settings.REFRESH_TOKEN_EXPIRE_DAYS),
            ip_address=ip_address,
            user_agent=(user_agent or "")[:255] or None,
        )
    )
    return raw


async def find_refresh_token(db: AsyncSession, raw: str) -> RefreshToken | None:
    result = await db.execute(
        select(RefreshToken).where(
            RefreshToken.token_hash == hash_refresh_token(raw)
        )
    )
    return result.scalar_one_or_none()


async def revoke_refresh_token(db: AsyncSession, row: RefreshToken) -> None:
    row.revoked_at = datetime.utcnow()
    db.add(row)


async def claim_refresh_token(db: AsyncSession, row: RefreshToken) -> bool:
    """原子地把令牌标记为已消费，返回是否由当前请求抢到。"""
    result = await db.execute(
        update(RefreshToken)
        .where(
            RefreshToken.id == row.id,
            RefreshToken.revoked_at.is_(None),
        )
        .values(revoked_at=datetime.utcnow())
    )
    return result.rowcount == 1


async def revoke_all_user_refresh_tokens(db: AsyncSession, user_id: str) -> None:
    await db.execute(
        update(RefreshToken)
        .where(
            RefreshToken.user_id == user_id,
            RefreshToken.revoked_at.is_(None),
        )
        .values(revoked_at=datetime.utcnow())
    )
