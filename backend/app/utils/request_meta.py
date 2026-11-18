"""客户端 IP 解析。

默认只信任 TCP 对端地址。只有在明确部署于反向代理之后
（TRUST_PROXY_HEADERS=true）时才读取代理头，避免伪造
X-Forwarded-For 绕过登录限流或污染审计日志。
"""
from app.config import settings


def client_ip(request) -> str:
    if settings.TRUST_PROXY_HEADERS:
        real_ip = request.headers.get("x-real-ip")
        if real_ip:
            return real_ip.strip()[:64]
        forwarded = request.headers.get("x-forwarded-for", "")
        if forwarded:
            # 取最后一跳：最靠近本服务的代理追加的值
            return forwarded.split(",")[-1].strip()[:64]
    return request.client.host[:64] if request.client else "unknown"
