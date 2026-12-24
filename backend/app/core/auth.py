"""Authentication and authorisation dependencies.

The router-level dependency `enforce_route_permission` classifies every request
against `app.core.route_permissions`. Unclassified routes are denied, so a new
endpoint cannot accidentally become public or unrestricted.
"""
from __future__ import annotations

import logging
import time
from typing import Any

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import get_db
from app.core.rbac import PermissionContext, load_permission_context
from app.core.redis import get_redis, init_redis
from app.core.route_permissions import AUTHENTICATED, PUBLIC, match
from app.core.security import decode_access_token
from app.models.models import User

logger = logging.getLogger(__name__)

oauth2_scheme = OAuth2PasswordBearer(
    tokenUrl=f"{settings.API_V1_STR}/auth/login", auto_error=False
)

_REVOKED_PREFIX = "auth:revoked:"
_UNSET: Any = object()


def _unauthorized() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="登录状态已失效，请重新登录",
        headers={"WWW-Authenticate": "Bearer"},
    )


# --------------------------------------------------------------------------- #
# Token revocation (logout / forced sign-out)
# --------------------------------------------------------------------------- #
async def revoke_jti(jti: str, expires_at: int) -> None:
    """Blacklist a token id until it would expire anyway."""
    client = get_redis() or await init_redis()
    if client is None:
        logger.warning("Redis 不可用，登出无法吊销令牌（令牌将在过期后失效）")
        return
    ttl = max(1, int(expires_at - time.time()))
    try:
        await client.setex(f"{_REVOKED_PREFIX}{jti}", ttl, "1")
    except Exception as exc:  # pragma: no cover
        logger.warning("吊销令牌失败：%s", exc)


async def is_jti_revoked(jti: str) -> bool:
    client = get_redis() or await init_redis()
    if client is None:
        return False  # fail open: never lock everyone out because Redis is down
    try:
        return bool(await client.exists(f"{_REVOKED_PREFIX}{jti}"))
    except Exception as exc:  # pragma: no cover
        logger.warning("读取令牌吊销状态失败，按未吊销处理：%s", exc)
        return False


# --------------------------------------------------------------------------- #
# User resolution
# --------------------------------------------------------------------------- #
async def resolve_user(request: Request, db: AsyncSession) -> User | None:
    """Resolve the caller from the bearer token, caching the result per request."""
    cached = getattr(request.state, "auth_user", _UNSET)
    if cached is not _UNSET:
        return cached

    user: User | None = None
    header = request.headers.get("authorization", "")
    if header.lower().startswith("bearer "):
        payload = decode_access_token(header[7:].strip())
        if payload is not None:
            jti = payload.get("jti")
            if jti and await is_jti_revoked(jti):
                logger.info("拒绝已吊销令牌 jti=%s", jti)
            else:
                try:
                    user_id = int(payload["sub"])
                except (KeyError, TypeError, ValueError):
                    user_id = None
                if user_id is not None:
                    candidate = await db.get(User, user_id)
                    if candidate is None or candidate.deleted_at is not None:
                        logger.info("令牌指向的用户不存在 user_id=%s", user_id)
                    elif candidate.token_version != payload.get("ver"):
                        logger.info("令牌版本已过期 user_id=%s", user_id)
                    else:
                        user = candidate

    request.state.auth_user = user
    return user


async def get_current_user(
    request: Request, db: AsyncSession = Depends(get_db)
) -> User:
    user = await resolve_user(request, db)
    if user is None:
        raise _unauthorized()
    return user


async def get_current_active_user(user: User = Depends(get_current_user)) -> User:
    if not user.is_active:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="账号已被禁用")
    return user


async def get_permission_context(
    request: Request,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_active_user),
) -> PermissionContext:
    ctx = getattr(request.state, "perm_ctx", None)
    if ctx is None:
        ctx = await load_permission_context(db, user)
        request.state.perm_ctx = ctx
    return ctx


def require_permission(code: str):
    """Explicit per-route guard, in addition to the router-level table."""

    async def dependency(
        ctx: PermissionContext = Depends(get_permission_context),
    ) -> PermissionContext:
        if not ctx.has(code):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="权限不足")
        return ctx

    return dependency


async def enforce_route_permission(
    request: Request, db: AsyncSession = Depends(get_db)
) -> None:
    """Router-level default-deny authorisation."""
    requirement = match(request.method, request.url.path)
    if requirement is None:
        logger.error("拒绝未登记权限的路由：%s %s", request.method, request.url.path)
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="该接口未开放")
    if requirement == PUBLIC:
        return

    user = await resolve_user(request, db)
    if user is None:
        raise _unauthorized()
    if not user.is_active:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="账号已被禁用")
    if requirement == AUTHENTICATED:
        return

    ctx = getattr(request.state, "perm_ctx", None)
    if ctx is None:
        ctx = await load_permission_context(db, user)
        request.state.perm_ctx = ctx
    if not ctx.has(requirement):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail=f"权限不足（需要 {requirement}）"
        )
