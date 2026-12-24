"""Response builders shared by several endpoints."""
from __future__ import annotations

from app.core.rbac import PermissionContext, context_from_user
from app.models.models import User
from app.schemas.schemas import ScopeModel, UserPermissionsResponse, UserResponse


def scope_models(user: User) -> list[ScopeModel]:
    return [
        ScopeModel(scope_type=a.scope_type, scope_id=a.scope_id)
        for a in (user.role_assignments or [])
    ]


def user_response(user: User, ctx: PermissionContext | None = None) -> UserResponse:
    ctx = ctx or context_from_user(user)
    return UserResponse(
        id=user.id,
        username=user.username,
        email=user.email,
        full_name=user.full_name,
        is_active=user.is_active,
        is_superuser=user.is_superuser,
        password_change_required=user.password_change_required,
        department_id=user.department_id,
        last_login_at=user.last_login_at,
        created_at=user.created_at,
        roles=list(ctx.roles),
        permissions=sorted(ctx.permissions),
        scopes=scope_models(user),
    )


def permissions_response(user: User, ctx: PermissionContext | None = None) -> UserPermissionsResponse:
    ctx = ctx or context_from_user(user)
    return UserPermissionsResponse(
        roles=list(ctx.roles),
        permissions=sorted(ctx.permissions),
        scopes=scope_models(user),
        is_superuser=user.is_superuser,
    )
