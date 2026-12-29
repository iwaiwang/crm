"""认证 API"""
from fastapi import APIRouter, Body, Depends, HTTPException, Request, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from datetime import datetime, timedelta
from typing import Optional
import json

from app.database import get_db
from app.models.user import User
from app.schemas.user import (
    UserLogin, TokenResponse, LoginResponse, UserResponse,
    TwoFactorSetupResponse, TwoFactorVerifyRequest, TwoFactorDisableRequest,
    RefreshRequest, LogoutRequest,
)
from app.services.login_lock import (
    begin_login_transaction, clear_login_failures, persist_login_failure,
    reject_login_lock,
)
from app.services.refresh_tokens import (
    claim_refresh_token,
    find_refresh_token,
    issue_refresh_token,
    revoke_all_user_refresh_tokens,
    revoke_refresh_token,
)
from app.utils.auth import (
    verify_password, get_password_hash, create_access_token,
    generate_totp_secret, verify_totp_code, generate_qr_code_uri, generate_qr_code_base64,
)
from app.utils.rate_limit import (
    clear_failures, enforce_rate_limit, record_failure,
)
from app.utils.request_meta import client_ip
from app.config import settings

router = APIRouter()
security = HTTPBearer(auto_error=False)


async def get_current_user(
    credentials: HTTPAuthorizationCredentials = Depends(security),
    db: AsyncSession = Depends(get_db),
) -> User:
    """获取当前登录用户"""
    if not credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="未提供认证信息",
        )

    try:
        from jose import jwt
        payload = jwt.decode(
            credentials.credentials,
            settings.SECRET_KEY,
            algorithms=[settings.ALGORITHM],
        )
        # 2FA 临时令牌只能用于 /2fa/verify，不能访问业务接口
        if payload.get("type") != "access":
            raise HTTPException(status_code=401, detail="无效的令牌类型")
        user_id = payload.get("sub")
        if not user_id:
            raise HTTPException(status_code=401, detail="无效的令牌")
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(status_code=401, detail="令牌验证失败")

    result = await db.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()

    if not user or not user.is_active:
        raise HTTPException(status_code=401, detail="用户不存在或已禁用")

    # 修改密码后递增版本号，使旧访问令牌立即失效
    if int(payload.get("token_version", 0)) != int(user.token_version or 0):
        raise HTTPException(status_code=401, detail="登录状态已失效，请重新登录")

    # 开启了 2FA 的账号，访问令牌必须来自完成动态码验证的登录流程
    if user.totp_enabled and not payload.get("2fa_verified"):
        raise HTTPException(status_code=401, detail="需要完成两步验证")

    return user


async def get_admin_user(current_user: User = Depends(get_current_user)) -> User:
    """仅管理员可访问的依赖。"""
    if current_user.role != "admin":
        raise HTTPException(status_code=403, detail="需要管理员权限")
    return current_user


def user_has_menu_permission(user: User, permission: str) -> bool:
    if user.role == "admin":
        return True
    try:
        permissions = json.loads(user.menu_permissions or "[]")
    except (json.JSONDecodeError, TypeError):
        permissions = []
    return permission in permissions


def user_has_any_menu_permission(user: User, permissions: list) -> bool:
    return any(
        user_has_menu_permission(user, permission)
        for permission in permissions
    )


def require_menu_permission(required_permission: str):
    """创建需要菜单权限的依赖"""
    async def permission_checker(
        current_user: User = Depends(get_current_user),
    ) -> User:
        if not user_has_menu_permission(current_user, required_permission):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="没有权限访问该资源",
            )
        return current_user
    return permission_checker


def require_any_menu_permission(required_permissions: list):
    """创建需要任意一个菜单权限的依赖"""
    async def permission_checker(
        current_user: User = Depends(get_current_user),
    ) -> User:
        if not user_has_any_menu_permission(current_user, required_permissions):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="没有权限访问该资源",
            )
        return current_user

    return permission_checker


def _request_meta(request: Request) -> tuple[Optional[str], Optional[str]]:
    return client_ip(request), request.headers.get("user-agent")


async def _issue_tokens(
    db: AsyncSession,
    user: User,
    twofa_verified: bool,
    request: Request,
) -> TokenResponse:
    access_token = create_access_token(
        data={
            "sub": user.id,
            "username": user.username,
            "2fa_verified": twofa_verified,
            "token_version": user.token_version or 0,
        },
        expires_delta=timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES),
    )
    ip, user_agent = _request_meta(request)
    refresh_token = await issue_refresh_token(
        db, user.id, ip_address=ip, user_agent=user_agent
    )
    await db.commit()
    return TokenResponse(
        access_token=access_token,
        refresh_token=refresh_token,
        user=UserResponse.model_validate(user),
    )


@router.post("/login", response_model=LoginResponse)
async def login(
    login_data: UserLogin,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    """用户登录"""
    scope = "login"
    enforce_rate_limit(request, scope, login_data.username)
    await begin_login_transaction(db)
    enforce_rate_limit(request, scope, login_data.username)

    result = await db.execute(select(User).where(User.username == login_data.username))
    user = result.scalar_one_or_none()
    if user:
        reject_login_lock(user)

    if not user or not verify_password(login_data.password, user.password_hash):
        if not user or user.is_active:
            record_failure(request, scope, login_data.username)
        if user and user.is_active:
            await persist_login_failure(db, user)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="用户名或密码错误",
        )

    if not user.is_active:
        raise HTTPException(status_code=400, detail="用户已被禁用")

    clear_failures(request, scope, login_data.username)

    # 开启 2FA 的账号：先只发临时令牌，动态码通过后才发正式令牌
    if user.totp_enabled:
        return LoginResponse(
            require_2fa=True,
            temp_token=_create_temp_token(user),
        )

    clear_login_failures(user)
    return await _issue_tokens(db, user, twofa_verified=False, request=request)


@router.post("/refresh", response_model=TokenResponse)
async def refresh_access_token(
    data: RefreshRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    """用刷新令牌换取新的访问令牌；刷新令牌一次性使用并轮换。"""
    await begin_login_transaction(db)
    row = await find_refresh_token(db, data.refresh_token)
    if not row:
        raise HTTPException(status_code=401, detail="刷新令牌无效")

    now = datetime.utcnow()
    grace = timedelta(seconds=settings.REFRESH_REUSE_GRACE_SECONDS)

    if row.revoked_at is not None:
        # 宽限期内视为并发轮换（多标签页），不牵连其他会话
        if now - row.revoked_at <= grace:
            raise HTTPException(status_code=401, detail="刷新令牌已失效")
        # 超出宽限期仍被使用，视为泄露：吊销该用户全部刷新令牌
        await revoke_all_user_refresh_tokens(db, row.user_id)
        await db.commit()
        raise HTTPException(status_code=401, detail="刷新令牌已失效")

    if row.expires_at <= now:
        raise HTTPException(status_code=401, detail="刷新令牌已过期")

    user = await db.get(User, row.user_id)
    if not user or not user.is_active:
        raise HTTPException(status_code=401, detail="用户不存在或已禁用")
    reject_login_lock(user)

    if not await claim_refresh_token(db, row):
        # 并发轮换：另一个请求刚刚消费了同一个令牌
        await db.refresh(row)
        if row.revoked_at and now - row.revoked_at <= grace:
            raise HTTPException(status_code=401, detail="刷新令牌已失效")
        await revoke_all_user_refresh_tokens(db, row.user_id)
        await db.commit()
        raise HTTPException(status_code=401, detail="刷新令牌已失效")
    access_token = create_access_token(
        data={
            "sub": user.id,
            "username": user.username,
            "2fa_verified": bool(user.totp_enabled),
            "token_version": user.token_version or 0,
        },
        expires_delta=timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES),
    )
    ip, user_agent = _request_meta(request)
    new_refresh_token = await issue_refresh_token(
        db, user.id, ip_address=ip, user_agent=user_agent
    )
    await db.commit()

    return TokenResponse(
        access_token=access_token,
        refresh_token=new_refresh_token,
    )


@router.get("/me", response_model=UserResponse)
async def get_current_user_info(current_user: User = Depends(get_current_user)):
    """获取当前用户信息"""
    return UserResponse.model_validate(current_user)


@router.post("/logout")
async def logout(
    data: Optional[LogoutRequest] = Body(default=None),
    db: AsyncSession = Depends(get_db),
):
    """用户登出：吊销提交的刷新令牌。"""
    if data and data.refresh_token:
        row = await find_refresh_token(db, data.refresh_token)
        if row and row.revoked_at is None:
            await revoke_refresh_token(db, row)
            await db.commit()
    return {"message": "登出成功"}


# ---- 2FA 辅助函数 ----

def _create_temp_token(user: User) -> str:
    return create_access_token(
        data={"sub": user.id, "token_version": user.token_version or 0},
        expires_delta=timedelta(minutes=2),
        token_type="2fa_temp",
    )


def _verify_temp_token(token_str: str) -> dict:
    """验证 2FA 临时令牌，返回 payload"""
    from jose import jwt as jose_jwt
    try:
        payload = jose_jwt.decode(
            token_str, settings.SECRET_KEY,
            algorithms=[settings.ALGORITHM],
        )
    except Exception:
        raise HTTPException(status_code=401, detail="令牌无效或已过期")
    if payload.get("type") != "2fa_temp":
        raise HTTPException(status_code=401, detail="无效的临时令牌")
    if not payload.get("sub"):
        raise HTTPException(status_code=401, detail="无效的令牌")
    return payload


# ---- 2FA 端点 ----

@router.post("/2fa/setup", response_model=TwoFactorSetupResponse)
async def setup_2fa(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """生成 TOTP 密钥和二维码"""
    if current_user.role != "admin":
        raise HTTPException(status_code=403, detail="仅管理员可设置两步验证")

    if current_user.totp_enabled:
        raise HTTPException(status_code=400, detail="两步验证已开启，请先关闭后再重新设置")

    secret = generate_totp_secret()
    current_user.totp_secret = secret
    await db.commit()

    qr_uri = generate_qr_code_uri(current_user.username, secret)
    qr_base64 = generate_qr_code_base64(qr_uri)

    return TwoFactorSetupResponse(
        secret=secret,
        qr_code_base64=qr_base64,
        qr_uri=qr_uri,
    )


@router.post("/2fa/verify-setup", response_model=TokenResponse)
async def verify_2fa_setup(
    data: TwoFactorVerifyRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """验证动态码并启用 2FA"""
    if current_user.role != "admin":
        raise HTTPException(status_code=403, detail="仅管理员可设置两步验证")

    if current_user.totp_enabled:
        raise HTTPException(status_code=400, detail="两步验证已开启")

    if not current_user.totp_secret:
        raise HTTPException(status_code=400, detail="请先获取两步验证密钥")

    if not verify_totp_code(current_user.totp_secret, data.code):
        raise HTTPException(status_code=400, detail="验证码错误，请检查验证器 App 时间是否同步")

    current_user.totp_enabled = True
    # 开启 2FA 后，之前签发的刷新令牌不再可信
    await revoke_all_user_refresh_tokens(db, current_user.id)

    return await _issue_tokens(
        db, current_user, twofa_verified=True, request=request
    )


@router.post("/2fa/verify", response_model=TokenResponse)
async def verify_2fa(
    data: TwoFactorVerifyRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    """登录第二步：验证动态码，返回正式 JWT"""
    payload = _verify_temp_token(data.token)
    user_id = payload["sub"]
    enforce_rate_limit(request, "2fa", user_id)
    await begin_login_transaction(db)
    enforce_rate_limit(request, "2fa", user_id)

    result = await db.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()
    if not user or not user.is_active:
        raise HTTPException(status_code=401, detail="用户不存在或已禁用")
    reject_login_lock(user)

    if int(payload.get("token_version", 0)) != int(user.token_version or 0):
        raise HTTPException(status_code=401, detail="登录状态已失效，请重新登录")

    if not user.totp_enabled or not user.totp_secret:
        raise HTTPException(status_code=400, detail="未设置两步验证")

    if not verify_totp_code(user.totp_secret, data.code):
        record_failure(request, "2fa", user_id)
        await persist_login_failure(db, user)
        raise HTTPException(status_code=400, detail="验证码错误")

    clear_failures(request, "2fa", user_id)
    clear_login_failures(user)
    return await _issue_tokens(db, user, twofa_verified=True, request=request)


@router.post("/2fa/disable")
async def disable_2fa(
    data: TwoFactorDisableRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """关闭两步验证"""
    if current_user.role != "admin":
        raise HTTPException(status_code=403, detail="仅管理员可操作")

    if not current_user.totp_enabled:
        raise HTTPException(status_code=400, detail="两步验证未开启")

    if not current_user.totp_secret:
        raise HTTPException(status_code=400, detail="无两步验证密钥")

    if not verify_totp_code(current_user.totp_secret, data.code):
        raise HTTPException(status_code=400, detail="验证码错误")

    current_user.totp_secret = None
    current_user.totp_enabled = False
    await revoke_all_user_refresh_tokens(db, current_user.id)
    await db.commit()
    return {"message": "两步验证已关闭"}
