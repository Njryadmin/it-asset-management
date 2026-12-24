"""Role catalogue (read-only: roles are defined in code and seeded at boot)."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import get_permission_context
from app.core.database import get_db
from app.core.rbac import PERMISSIONS, PermissionContext
from app.models.rbac import Role
from app.schemas.schemas import RoleResponse

router = APIRouter(prefix="/roles", tags=["角色权限"])


@router.get("", response_model=list[RoleResponse])
async def list_roles(
    db: AsyncSession = Depends(get_db),
    _ctx: PermissionContext = Depends(get_permission_context),
) -> list[RoleResponse]:
    roles = (await db.execute(select(Role).order_by(Role.id))).scalars().all()
    return [RoleResponse.model_validate(role) for role in roles]


@router.get("/permissions")
async def list_permissions(
    _ctx: PermissionContext = Depends(get_permission_context),
) -> dict[str, str]:
    """Permission catalogue, so the UI can label codes without hardcoding them."""
    return PERMISSIONS
