"""登录/2FA 的进程内失败次数限制。

同时限制「IP + 账号」和「IP」两个维度：
- 前者防止针对单个账号的暴力破解；
- 后者防止从同一来源喷洒大量账号。

单进程 uvicorn 下有效；将来多 worker 部署时应换成 Redis 等共享存储。
"""
import time
from collections import defaultdict, deque

from fastapi import HTTPException, Request

from app.config import settings
from app.utils.request_meta import client_ip

_attempts: dict[tuple[str, str, str], deque[float]] = defaultdict(deque)

IP_BUCKET = "*"


def _key(scope: str, ip: str, identifier: str) -> tuple[str, str, str]:
    return (scope, ip, (identifier or "").strip().lower())


def _prune(bucket: deque[float], now: float) -> None:
    window = settings.LOGIN_WINDOW_SECONDS
    while bucket and now - bucket[0] > window:
        bucket.popleft()


def enforce_rate_limit(request: Request, scope: str, identifier: str) -> None:
    ip = client_ip(request)
    now = time.monotonic()

    # 只读不创建：避免攻击者为任意用户名撑大内存表
    user_key = _key(scope, ip, identifier)
    user_bucket = _attempts.get(user_key)
    if user_bucket is not None:
        _prune(user_bucket, now)
        if len(user_bucket) >= settings.LOGIN_MAX_ATTEMPTS:
            raise HTTPException(status_code=429, detail="尝试次数过多，请稍后再试")
        if not user_bucket:
            _attempts.pop(user_key, None)

    ip_key = _key(scope, ip, IP_BUCKET)
    ip_bucket = _attempts.get(ip_key)
    if ip_bucket is not None:
        _prune(ip_bucket, now)
        if len(ip_bucket) >= settings.LOGIN_MAX_ATTEMPTS_PER_IP:
            raise HTTPException(status_code=429, detail="尝试次数过多，请稍后再试")
        if not ip_bucket:
            _attempts.pop(ip_key, None)


def _sweep(now: float) -> None:
    """超过阈值时清理过期空桶，防止内存无限增长。"""
    if len(_attempts) < 1000:
        return
    stale = []
    for key, bucket in _attempts.items():
        _prune(bucket, now)
        if not bucket:
            stale.append(key)
    for key in stale:
        _attempts.pop(key, None)


def record_failure(request: Request, scope: str, identifier: str) -> None:
    ip = client_ip(request)
    now = time.monotonic()
    _attempts[_key(scope, ip, identifier)].append(now)
    _attempts[_key(scope, ip, IP_BUCKET)].append(now)
    _sweep(now)


def clear_failures(request: Request, scope: str, identifier: str) -> None:
    _attempts.pop(_key(scope, client_ip(request), identifier), None)


def reset_rate_limits() -> None:
    """测试用：清空所有计数。"""
    _attempts.clear()
