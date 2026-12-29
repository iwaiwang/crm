"""用户管理 API"""
from fastapi import APIRouter, Depends, HTTPException, UploadFile, File, Body
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from typing import Optional, List
import json
import os
import uuid
from datetime import timezone

from app.api.auth import get_admin_user, get_current_user
from app.database import get_db
from app.models.user import User
from app.schemas.user import AdminUserResponse, LoginLockResponse, UserResponse, UserUpdate, UserCreate
from app.services.login_lock import LOCK_REASON, is_login_locked
from app.services.refresh_tokens import revoke_all_user_refresh_tokens
from app.utils.auth import get_password_hash, verify_password
from app.utils.upload_security import validate_avatar_upload
from app.config import settings

router = APIRouter()


def _admin_user_response(user: User) -> AdminUserResponse:
    response = AdminUserResponse.model_validate(user)
    if is_login_locked(user):
        response.login_lock = LoginLockResponse(
            reason=LOCK_REASON,
            locked_at=user.login_locked_at.replace(tzinfo=timezone.utc),
            locked_until=user.login_locked_until.replace(tzinfo=timezone.utc),
        )
    return response


@router.get("", response_model=List[AdminUserResponse])
async def get_users(
    admin: User = Depends(get_admin_user),
    db: AsyncSession = Depends(get_db),
):
    """获取所有用户列表（管理员）"""
    result = await db.execute(select(User).order_by(User.created_at.desc()))
    users = result.scalars().all()
    return [_admin_user_response(user) for user in users]


@router.get("/{user_id}", response_model=AdminUserResponse)
async def get_user(
    user_id: str,
    admin: User = Depends(get_admin_user),
    db: AsyncSession = Depends(get_db),
):
    """获取用户详情（管理员）"""
    result = await db.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()

    if not user:
        raise HTTPException(status_code=404, detail="用户不存在")

    return _admin_user_response(user)


@router.post("", response_model=UserResponse)
async def create_user(
    username: str = Body(...),
    password: str = Body(...),
    email: Optional[str] = Body(None),
    role: Optional[str] = Body("user"),
    is_active: Optional[bool] = Body(True),
    menu_permissions: Optional[List[str]] = Body(None),
    admin: User = Depends(get_admin_user),
    db: AsyncSession = Depends(get_db),
):
    """创建用户（管理员）"""
    result = await db.execute(select(User).where(User.username == username))
    if result.scalar_one_or_none():
        raise HTTPException(status_code=400, detail="用户名已存在")

    # 将空字符串转换为 None，避免唯一约束冲突
    email_value = email if email and email.strip() else None

    db_user = User(
        username=username,
        email=email_value,
        password_hash=get_password_hash(password),
        role=role,
        is_active=is_active,
        menu_permissions=json.dumps(menu_permissions or []),
    )
    db.add(db_user)
    await db.commit()
    await db.refresh(db_user)

    return UserResponse.model_validate(db_user)


@router.put("/profile", response_model=UserResponse)
async def update_profile(
    username: Optional[str] = None,
    email: Optional[str] = None,
    avatar: Optional[str] = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """更新个人信息"""
    # 更新字段
    if username and username != current_user.username:
        exist_result = await db.execute(select(User).where(User.username == username))
        if exist_result.scalar_one_or_none():
            raise HTTPException(status_code=400, detail="用户名已存在")
        current_user.username = username

    if email and email != current_user.email:
        current_user.email = email

    if avatar is not None:
        current_user.avatar = avatar

    await db.commit()
    await db.refresh(current_user)

    return UserResponse.model_validate(current_user)


@router.post("/upload-avatar")
async def upload_avatar(
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """上传头像"""
    content = await file.read()
    ext = validate_avatar_upload(file.filename, content)

    # 创建上传目录
    upload_dir = os.path.join(settings.UPLOAD_DIR, "avatars")
    os.makedirs(upload_dir, exist_ok=True)

    # 使用安全随机 UUID 与校验后的规范扩展名保存
    filename = f"{uuid.uuid4()}{ext}"
    filepath = os.path.join(upload_dir, filename)

    with open(filepath, "wb") as f:
        f.write(content)

    # 更新用户头像
    avatar_url = f"/uploads/avatars/{filename}"
    current_user.avatar = avatar_url
    await db.commit()

    return {"avatar": avatar_url}


@router.post("/change-password")
async def change_password(
    old_password: str,
    new_password: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """修改密码"""
    # 验证旧密码
    if not verify_password(old_password, current_user.password_hash):
        raise HTTPException(status_code=400, detail="原密码错误")

    # 更新密码：版本号递增使旧访问令牌失效，同时吊销全部刷新令牌
    current_user.password_hash = get_password_hash(new_password)
    current_user.token_version = (current_user.token_version or 0) + 1
    await revoke_all_user_refresh_tokens(db, current_user.id)
    await db.commit()

    return {"message": "密码修改成功"}


@router.put("/{user_id}", response_model=UserResponse)
async def update_user(
    user_id: str,
    user_data: UserUpdate,
    admin: User = Depends(get_admin_user),
    db: AsyncSession = Depends(get_db),
):
    """更新用户信息（管理员）"""
    result = await db.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()

    if not user:
        raise HTTPException(status_code=404, detail="用户不存在")

    if user_data.username and user_data.username != user.username:
        exist_result = await db.execute(select(User).where(User.username == user_data.username))
        if exist_result.scalar_one_or_none():
            raise HTTPException(status_code=400, detail="用户名已存在")
        user.username = user_data.username

    if user_data.email and user_data.email != user.email:
        user.email = user_data.email

    if user_data.role:
        user.role = user_data.role

    if user_data.is_active is not None:
        user.is_active = user_data.is_active
        if not user_data.is_active:
            await revoke_all_user_refresh_tokens(db, user.id)

    if user_data.menu_permissions is not None:
        user.menu_permissions = json.dumps(user_data.menu_permissions)

    await db.commit()
    await db.refresh(user)

    return UserResponse.model_validate(user)


@router.delete("/{user_id}")
async def delete_user(
    user_id: str,
    admin: User = Depends(get_admin_user),
    db: AsyncSession = Depends(get_db),
):
    """删除用户（管理员）"""
    result = await db.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()

    if not user:
        raise HTTPException(status_code=404, detail="用户不存在")

    if user.username == "admin":
        raise HTTPException(status_code=400, detail="不能删除管理员账号")

    await revoke_all_user_refresh_tokens(db, user.id)
    await db.delete(user)
    await db.commit()

    return {"message": "删除成功"}


@router.post("/{user_id}/reset-password")
async def reset_password(
    user_id: str,
    new_password: str,
    admin: User = Depends(get_admin_user),
    db: AsyncSession = Depends(get_db),
):
    """重置用户密码（管理员）"""
    result = await db.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()

    if not user:
        raise HTTPException(status_code=404, detail="用户不存在")

    user.password_hash = get_password_hash(new_password)
    user.token_version = (user.token_version or 0) + 1
    await revoke_all_user_refresh_tokens(db, user.id)
    await db.commit()

    return {"message": "密码重置成功"}
