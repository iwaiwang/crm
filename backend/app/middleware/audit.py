"""写操作审计中间件。

记录所有 POST/PUT/PATCH/DELETE 请求（含失败的登录尝试）。
不记录请求体或请求头，避免密码等敏感信息落库。
"""
import sys
import time

from jose import jwt
from starlette.middleware.base import BaseHTTPMiddleware

from app.config import settings
from app.database import async_session_maker
from app.models.audit_log import AuditLog
from app.utils.request_meta import client_ip

MUTATING_METHODS = {"POST", "PUT", "PATCH", "DELETE"}


def _identity(request) -> tuple[str | None, str | None]:
    header = request.headers.get("authorization", "")
    if not header.startswith("Bearer "):
        return None, None
    try:
        payload = jwt.decode(
            header[7:],
            settings.SECRET_KEY,
            algorithms=[settings.ALGORITHM],
        )
    except Exception:
        return None, None
    return payload.get("sub"), payload.get("username")


def _resource(path: str) -> tuple[str | None, str | None]:
    parts = [part for part in path.split("/") if part]
    if len(parts) >= 2 and parts[0] == "api":
        resource_id = parts[2][:100] if len(parts) > 2 else None
        return parts[1][:50], resource_id
    return None, None


class AuditMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request, call_next):
        started = time.perf_counter()
        status_code = 500
        try:
            response = await call_next(request)
            status_code = response.status_code
            return response
        finally:
            if request.method in MUTATING_METHODS:
                try:
                    await self._record(
                        request,
                        status_code,
                        int((time.perf_counter() - started) * 1000),
                    )
                except Exception as exc:  # 审计失败不能影响业务请求
                    print(f"[AUDIT] failed to write log: {exc}", file=sys.stderr)

    async def _record(self, request, status_code: int, duration_ms: int) -> None:
        user_id, username = _identity(request)
        resource_type, resource_id = _resource(request.url.path)
        async with async_session_maker() as session:
            session.add(
                AuditLog(
                    user_id=user_id,
                    username=(username or "")[:50] or None,
                    ip_address=client_ip(request),
                    method=request.method,
                    path=request.url.path[:500],
                    resource_type=resource_type,
                    resource_id=resource_id,
                    status_code=status_code,
                    duration_ms=duration_ms,
                    user_agent=(request.headers.get("user-agent") or "")[:255]
                    or None,
                )
            )
            await session.commit()
