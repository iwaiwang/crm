"""Persistent per-account state for interactive login."""
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.user import User

FAILURE_THRESHOLD = 5
LOCK_DURATION = timedelta(hours=24)
LOCK_REASON = "连续5次登录验证失败"
LOCK_MESSAGE = "账号暂时冻结，请稍后再试"


async def begin_login_transaction(db: AsyncSession) -> None:
    # SQLite serializes writers across connections and processes. Acquire the
    # writer lock before reading credentials, the manual flag or the counter.
    await db.execute(text("BEGIN IMMEDIATE"))


def utc_now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def is_login_locked(user: User) -> bool:
    return user.login_locked_until is not None and utc_now() < user.login_locked_until


def reject_login_lock(user: User) -> None:
    if is_login_locked(user):
        raise HTTPException(status_code=423, detail=LOCK_MESSAGE)


def clear_login_failures(user: User) -> None:
    user.login_failure_count = 0
    user.login_locked_at = None
    user.login_locked_until = None


async def persist_login_failure(db: AsyncSession, user: User) -> None:
    if user.login_locked_until is not None:
        # A live lock was already rejected. Start a new streak after expiry.
        clear_login_failures(user)
    user.login_failure_count = (user.login_failure_count or 0) + 1
    locked = user.login_failure_count == FAILURE_THRESHOLD
    if locked:
        user.login_locked_at = utc_now()
        user.login_locked_until = user.login_locked_at + LOCK_DURATION
    # Commit before the endpoint raises an HTTP error and the dependency rolls back.
    await db.commit()
    if locked:
        raise HTTPException(status_code=423, detail=LOCK_MESSAGE)
