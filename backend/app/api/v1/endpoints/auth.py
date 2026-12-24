"""Authentication endpoints: login, logout, registration, password change."""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import get_current_active_user, get_permission_context, revoke_jti
from app.core.config import settings
from app.core.database import get_db
from app.core.rate_limit import rate_limit
from app.core.rbac import PermissionContext
from app.core.security import (
    PasswordPolicyError,
    create_access_token,
    decode_access_token,
    hash_password,
    validate_password_strength,
    verify_dummy_password,
    verify_password,
)
from app.models.models import User
from app.schemas.schemas import (
    PasswordChangeRequest,
    Token,
    UserCreate,
    UserResponse,
)
from app.services.audit_service import log_action
from app.services.presenters import user_response

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/auth", tags=["认证"])

_INVALID_CREDENTIALS = "用户名或密码错误"


def _now() -> datetime:
    return datetime.now(timezone.utc)


async def _find_active_user(db: AsyncSession, username: str) -> User | None:
    result = await db.execute(
        select(User).where(User.username == username, User.deleted_at.is_(None))
    )
    return result.scalar_one_or_none()


@router.post(
    "/login",
    response_model=Token,
    dependencies=[rate_limit(settings.RATE_LIMIT_LOGIN, "login")],
)
async def login(
    request: Request,
    form_data: OAuth2PasswordRequestForm = Depends(),
    db: AsyncSession = Depends(get_db),
) -> Token:
    user = await _find_active_user(db, form_data.username)

    if user is None:
        # Burn comparable CPU so a missing account is not detectable by timing.
        verify_dummy_password(form_data.password)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=_INVALID_CREDENTIALS,
            headers={"WWW-Authenticate": "Bearer"},
        )

    now = _now()
    if user.locked_until and user.locked_until > now:
        remaining = int((user.locked_until - now).total_seconds() // 60) + 1
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"账号已锁定，请 {remaining} 分钟后再试",
        )

    if not verify_password(form_data.password, user.hashed_password):
        user.failed_login_attempts = (user.failed_login_attempts or 0) + 1
        if user.failed_login_attempts >= settings.LOGIN_MAX_FAILED_ATTEMPTS:
            user.locked_until = now + timedelta(minutes=settings.LOGIN_LOCKOUT_MINUTES)
            user.failed_login_attempts = 0
            logger.warning("账号锁定 username=%s", user.username)
        await log_action(
            db,
            biz_type="auth",
            biz_id=user.id,
            action="LOGIN_FAILED",
            actor=user,
            summary=f"登录失败：{user.username}",
        )
        await db.commit()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=_INVALID_CREDENTIALS,
            headers={"WWW-Authenticate": "Bearer"},
        )

    if not user.is_active:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="账号已被禁用")

    user.failed_login_attempts = 0
    user.locked_until = None
    user.last_login_at = now

    token, _jti, _exp = create_access_token(
        subject=user.id, username=user.username, token_version=user.token_version
    )
    await log_action(
        db,
        biz_type="auth",
        biz_id=user.id,
        action="LOGIN",
        actor=user,
        summary=f"登录成功：{user.username}",
    )
    await db.commit()

    return Token(access_token=token, password_change_required=user.password_change_required)


@router.post(
    "/register",
    response_model=UserResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[rate_limit(settings.RATE_LIMIT_SENSITIVE, "register")],
)
async def register(
    user_in: UserCreate,
    db: AsyncSession = Depends(get_db),
) -> UserResponse:
    if not settings.ALLOW_PUBLIC_REGISTRATION:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="公开注册已禁用，请联系管理员创建账号",
        )

    try:
        validate_password_strength(user_in.password)
    except PasswordPolicyError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    existing = await db.execute(
        select(User.id).where(
            (User.username == user_in.username) | (User.email == user_in.email)
        )
    )
    if existing.scalar_one_or_none() is not None:
        raise HTTPException(status_code=409, detail="用户名或邮箱已被使用")

    # Self-registration can never grant privileges.
    user = User(
        username=user_in.username,
        email=user_in.email,
        full_name=user_in.full_name,
        hashed_password=hash_password(user_in.password),
        is_superuser=False,
        is_active=True,
        password_change_required=True,
    )
    db.add(user)
    await db.flush()
    await log_action(
        db,
        biz_type="users",
        biz_id=user.id,
        action="REGISTER",
        actor=user,
        after={"username": user.username, "email": user.email},
        summary=f"用户自助注册：{user.username}",
    )
    await db.commit()
    await db.refresh(user)
    return user_response(user)


@router.get("/me", response_model=UserResponse)
async def get_me(
    current_user: User = Depends(get_current_active_user),
    ctx: PermissionContext = Depends(get_permission_context),
) -> UserResponse:
    return user_response(current_user, ctx)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(
    request: Request,
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
) -> None:
    """Revoke the presented token so it cannot be replayed after sign-out."""
    header = request.headers.get("authorization", "")
    if header.lower().startswith("bearer "):
        payload = decode_access_token(header[7:].strip())
        if payload and payload.get("jti"):
            await revoke_jti(payload["jti"], int(payload.get("exp", 0)))
    await log_action(
        db,
        biz_type="auth",
        biz_id=current_user.id,
        action="LOGOUT",
        actor=current_user,
        summary=f"登出：{current_user.username}",
    )
    await db.commit()


@router.post("/change-password", response_model=Token)
async def change_password(
    password_data: PasswordChangeRequest,
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
) -> Token:
    # The old password is only skipped while a forced change is pending, which
    # the account can only enter through an administrator reset.
    if not current_user.password_change_required:
        if not password_data.old_password:
            raise HTTPException(status_code=400, detail="请提供当前密码")
        if not verify_password(password_data.old_password, current_user.hashed_password):
            raise HTTPException(status_code=400, detail="当前密码错误")

    try:
        validate_password_strength(password_data.new_password)
    except PasswordPolicyError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    if verify_password(password_data.new_password, current_user.hashed_password):
        raise HTTPException(status_code=400, detail="新密码不能与当前密码相同")

    current_user.hashed_password = hash_password(password_data.new_password)
    current_user.password_change_required = False
    current_user.failed_login_attempts = 0
    current_user.locked_until = None
    # Invalidate every other session, then hand the caller a fresh token.
    current_user.token_version = (current_user.token_version or 0) + 1

    token, _jti, _exp = create_access_token(
        subject=current_user.id,
        username=current_user.username,
        token_version=current_user.token_version,
    )
    await log_action(
        db,
        biz_type="users",
        biz_id=current_user.id,
        action="PASSWORD_CHANGE",
        actor=current_user,
        summary=f"用户修改密码：{current_user.username}",
    )
    await db.commit()

    return Token(access_token=token, password_change_required=False)
