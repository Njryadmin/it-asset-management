"""User administration, including role assignment."""
from __future__ import annotations

import logging
import secrets
import string
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import get_current_active_user, get_permission_context
from app.core.database import get_db
from app.core.rbac import PermissionContext
from app.core.security import (
    PasswordPolicyError,
    hash_password,
    validate_password_strength,
    verify_password,
)
from app.models.models import Department, User
from app.models.rbac import Role, UserRole
from app.schemas.schemas import (
    AdminPasswordChangeRequest,
    PasswordChangeRequest,
    PasswordResetResponse,
    RoleAssignment,
    UserCreate,
    UserListResponse,
    UserPermissionsResponse,
    UserResponse,
    UserRolesUpdate,
    UserUpdate,
)
from app.services.audit_service import log_action, snapshot
from app.services.presenters import permissions_response, user_response

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/users", tags=["用户管理"])

_USER_FIELDS = ["username", "email", "full_name", "is_active", "is_superuser", "department_id"]


def _now() -> datetime:
    return datetime.now(timezone.utc)


async def _get_user_or_404(db: AsyncSession, user_id: int) -> User:
    result = await db.execute(
        select(User).where(User.id == user_id, User.deleted_at.is_(None))
    )
    user = result.scalar_one_or_none()
    if user is None:
        raise HTTPException(status_code=404, detail="用户不存在")
    return user


async def _count_active_superusers(db: AsyncSession, exclude_id: int | None = None) -> int:
    stmt = select(func.count()).select_from(User).where(
        User.is_superuser.is_(True), User.is_active.is_(True), User.deleted_at.is_(None)
    )
    if exclude_id is not None:
        stmt = stmt.where(User.id != exclude_id)
    return int((await db.execute(stmt)).scalar_one())


def _generate_temp_password() -> str:
    alphabet = string.ascii_letters + string.digits
    body = "".join(secrets.choice(alphabet) for _ in range(14))
    return f"{body}Aa1!"


@router.get("/me/permissions", response_model=UserPermissionsResponse)
async def get_my_permissions(
    current_user: User = Depends(get_current_active_user),
    ctx: PermissionContext = Depends(get_permission_context),
) -> UserPermissionsResponse:
    return permissions_response(current_user, ctx)


@router.get("", response_model=UserListResponse)
async def list_users(
    keyword: str | None = Query(default=None, max_length=100),
    is_active: bool | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
    _ctx: PermissionContext = Depends(get_permission_context),
) -> UserListResponse:
    filters = [User.deleted_at.is_(None)]
    if keyword:
        like = f"%{keyword.strip()}%"
        filters.append(
            User.username.ilike(like) | User.email.ilike(like) | User.full_name.ilike(like)
        )
    if is_active is not None:
        filters.append(User.is_active.is_(is_active))

    total = int(
        (await db.execute(select(func.count()).select_from(User).where(*filters))).scalar_one()
    )
    rows = (
        await db.execute(
            select(User)
            .where(*filters)
            .order_by(User.id)
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    ).scalars().all()
    return UserListResponse(total=total, items=[user_response(u) for u in rows])


@router.get("/{user_id}", response_model=UserResponse)
async def get_user(
    user_id: int,
    db: AsyncSession = Depends(get_db),
    _ctx: PermissionContext = Depends(get_permission_context),
) -> UserResponse:
    return user_response(await _get_user_or_404(db, user_id))


@router.post("", response_model=UserResponse, status_code=status.HTTP_201_CREATED)
async def create_user(
    user_in: UserCreate,
    db: AsyncSession = Depends(get_db),
    actor: User = Depends(get_current_active_user),
    ctx: PermissionContext = Depends(get_permission_context),
) -> UserResponse:
    if user_in.is_superuser and not ctx.is_superuser:
        raise HTTPException(status_code=403, detail="只有超级管理员可以创建管理员账号")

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

    user = User(
        username=user_in.username,
        email=user_in.email,
        full_name=user_in.full_name,
        hashed_password=hash_password(user_in.password),
        is_superuser=user_in.is_superuser,
        is_active=user_in.is_active,
        password_change_required=True,
    )
    db.add(user)
    await db.flush()
    await log_action(
        db,
        biz_type="users",
        biz_id=user.id,
        action="CREATE",
        actor=actor,
        after=snapshot(user, _USER_FIELDS),
        summary=f"创建用户：{user.username}",
    )
    await db.commit()
    await db.refresh(user)
    return user_response(user)


@router.put("/{user_id}", response_model=UserResponse)
async def update_user(
    user_id: int,
    user_in: UserUpdate,
    db: AsyncSession = Depends(get_db),
    actor: User = Depends(get_current_active_user),
    ctx: PermissionContext = Depends(get_permission_context),
) -> UserResponse:
    user = await _get_user_or_404(db, user_id)
    before = snapshot(user, _USER_FIELDS)

    if user_in.is_superuser is not None and user_in.is_superuser != user.is_superuser:
        if not ctx.is_superuser:
            raise HTTPException(status_code=403, detail="只有超级管理员可以变更管理员权限")
        if not user_in.is_superuser and await _count_active_superusers(db, exclude_id=user.id) == 0:
            raise HTTPException(status_code=400, detail="不能移除最后一个超级管理员")

    if user_in.is_active is False and user.id == actor.id:
        raise HTTPException(status_code=400, detail="不能禁用自己的账号")

    if user_in.email and user_in.email != user.email:
        taken = await db.execute(
            select(User.id).where(User.email == user_in.email, User.id != user.id)
        )
        if taken.scalar_one_or_none() is not None:
            raise HTTPException(status_code=409, detail="邮箱已被使用")
        user.email = user_in.email

    if user_in.full_name is not None:
        user.full_name = user_in.full_name

    if user_in.department_id is not None:
        department = await db.get(Department, user_in.department_id)
        if department is None:
            raise HTTPException(status_code=404, detail="部门不存在")
        user.department_id = user_in.department_id

    if user_in.is_active is not None:
        user.is_active = user_in.is_active
        if not user_in.is_active:
            user.token_version = (user.token_version or 0) + 1  # kill live sessions

    if user_in.is_superuser is not None:
        user.is_superuser = user_in.is_superuser

    if user_in.password:
        try:
            validate_password_strength(user_in.password)
        except PasswordPolicyError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        user.hashed_password = hash_password(user_in.password)
        user.password_change_required = True
        user.token_version = (user.token_version or 0) + 1

    await log_action(
        db,
        biz_type="users",
        biz_id=user.id,
        action="UPDATE",
        actor=actor,
        before=before,
        after=snapshot(user, _USER_FIELDS),
        summary=f"更新用户：{user.username}",
    )
    await db.commit()
    await db.refresh(user)
    return user_response(user)


@router.post("/{user_id}/toggle-status", response_model=UserResponse)
async def toggle_user_status(
    user_id: int,
    db: AsyncSession = Depends(get_db),
    actor: User = Depends(get_current_active_user),
    _ctx: PermissionContext = Depends(get_permission_context),
) -> UserResponse:
    user = await _get_user_or_404(db, user_id)
    if user.id == actor.id:
        raise HTTPException(status_code=400, detail="不能禁用自己的账号")
    if user.is_active and user.is_superuser:
        if await _count_active_superusers(db, exclude_id=user.id) == 0:
            raise HTTPException(status_code=400, detail="不能禁用最后一个超级管理员")

    before = snapshot(user, _USER_FIELDS)
    user.is_active = not user.is_active
    if not user.is_active:
        user.token_version = (user.token_version or 0) + 1

    await log_action(
        db,
        biz_type="users",
        biz_id=user.id,
        action="TOGGLE_STATUS",
        actor=actor,
        before=before,
        after=snapshot(user, _USER_FIELDS),
        summary=f"{'启用' if user.is_active else '禁用'}用户：{user.username}",
    )
    await db.commit()
    await db.refresh(user)
    return user_response(user)


@router.delete("/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_user(
    user_id: int,
    db: AsyncSession = Depends(get_db),
    actor: User = Depends(get_current_active_user),
    _ctx: PermissionContext = Depends(get_permission_context),
) -> None:
    """Soft delete: history (assets, approvals, audit) must survive."""
    user = await _get_user_or_404(db, user_id)
    if user.id == actor.id:
        raise HTTPException(status_code=400, detail="不能删除自己的账号")
    if user.is_superuser and await _count_active_superusers(db, exclude_id=user.id) == 0:
        raise HTTPException(status_code=400, detail="不能删除最后一个超级管理员")

    before = snapshot(user, _USER_FIELDS)
    user.deleted_at = _now()
    user.is_active = False
    user.token_version = (user.token_version or 0) + 1

    await log_action(
        db,
        biz_type="users",
        biz_id=user.id,
        action="DELETE",
        actor=actor,
        before=before,
        after=snapshot(user, _USER_FIELDS),
        summary=f"删除用户（软删除）：{user.username}",
    )
    await db.commit()


@router.put("/{user_id}/password")
async def change_user_password(
    user_id: int,
    payload: PasswordChangeRequest | AdminPasswordChangeRequest,
    db: AsyncSession = Depends(get_db),
    actor: User = Depends(get_current_active_user),
    ctx: PermissionContext = Depends(get_permission_context),
) -> dict:
    user = await _get_user_or_404(db, user_id)
    is_self = user.id == actor.id

    if not is_self and not ctx.has("users:write"):
        raise HTTPException(status_code=403, detail="权限不足")

    if is_self:
        old_password = getattr(payload, "old_password", None)
        if not user.password_change_required:
            if not old_password:
                raise HTTPException(status_code=400, detail="请提供当前密码")
            if not verify_password(old_password, user.hashed_password):
                raise HTTPException(status_code=400, detail="当前密码错误")

    try:
        validate_password_strength(payload.new_password)
    except PasswordPolicyError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    user.hashed_password = hash_password(payload.new_password)
    user.password_change_required = False
    user.failed_login_attempts = 0
    user.locked_until = None
    user.token_version = (user.token_version or 0) + 1

    await log_action(
        db,
        biz_type="users",
        biz_id=user.id,
        action="PASSWORD_CHANGE",
        actor=actor,
        summary=f"{'用户' if is_self else '管理员'}修改密码：{user.username}",
    )
    await db.commit()
    return {"message": "密码修改成功"}


@router.post("/{user_id}/reset-password", response_model=PasswordResetResponse)
async def reset_user_password(
    user_id: int,
    db: AsyncSession = Depends(get_db),
    actor: User = Depends(get_current_active_user),
    _ctx: PermissionContext = Depends(get_permission_context),
) -> PasswordResetResponse:
    user = await _get_user_or_404(db, user_id)
    temporary = _generate_temp_password()
    user.hashed_password = hash_password(temporary)
    user.password_change_required = True
    user.failed_login_attempts = 0
    user.locked_until = None
    user.token_version = (user.token_version or 0) + 1

    await log_action(
        db,
        biz_type="users",
        biz_id=user.id,
        action="PASSWORD_RESET",
        actor=actor,
        summary=f"重置用户密码：{user.username}",
    )
    await db.commit()
    return PasswordResetResponse(temporary_password=temporary)


@router.get("/{user_id}/roles", response_model=list[RoleAssignment])
async def get_user_roles(
    user_id: int,
    db: AsyncSession = Depends(get_db),
    _ctx: PermissionContext = Depends(get_permission_context),
) -> list[RoleAssignment]:
    user = await _get_user_or_404(db, user_id)
    return [
        RoleAssignment(role_code=a.role.code, scope_type=a.scope_type, scope_id=a.scope_id)
        for a in (user.role_assignments or [])
        if a.role is not None
    ]


@router.put("/{user_id}/roles", response_model=list[RoleAssignment])
async def set_user_roles(
    user_id: int,
    payload: UserRolesUpdate,
    db: AsyncSession = Depends(get_db),
    actor: User = Depends(get_current_active_user),
    ctx: PermissionContext = Depends(get_permission_context),
) -> list[RoleAssignment]:
    user = await _get_user_or_404(db, user_id)

    codes = {a.role_code for a in payload.assignments}
    if not codes:
        raise HTTPException(status_code=400, detail="至少保留一个角色")
    if "admin" in codes and not ctx.is_superuser:
        raise HTTPException(status_code=403, detail="只有超级管理员可以授予管理员角色")

    roles = {
        role.code: role
        for role in (await db.execute(select(Role).where(Role.code.in_(codes)))).scalars().all()
    }
    missing = codes - set(roles)
    if missing:
        raise HTTPException(status_code=404, detail=f"角色不存在：{', '.join(sorted(missing))}")

    department_ids = {a.scope_id for a in payload.assignments if a.scope_type == "department"}
    if department_ids:
        found = (
            await db.execute(select(Department.id).where(Department.id.in_(department_ids)))
        ).scalars().all()
        missing_departments = department_ids - set(found)
        if missing_departments:
            raise HTTPException(
                status_code=404, detail=f"部门不存在：{sorted(missing_departments)}"
            )

    before = [
        {"role_code": a.role.code, "scope_type": a.scope_type, "scope_id": a.scope_id}
        for a in (user.role_assignments or [])
        if a.role is not None
    ]

    for assignment in list(user.role_assignments or []):
        await db.delete(assignment)
    await db.flush()

    for item in payload.assignments:
        db.add(
            UserRole(
                user_id=user.id,
                role_id=roles[item.role_code].id,
                scope_type=item.scope_type,
                scope_id=item.scope_id if item.scope_type == "department" else None,
            )
        )
    await db.flush()

    await log_action(
        db,
        biz_type="users",
        biz_id=user.id,
        action="SET_ROLES",
        actor=actor,
        before={"assignments": before},
        after={"assignments": [a.model_dump() for a in payload.assignments]},
        summary=f"设置用户角色：{user.username}",
    )
    await db.commit()
    await db.refresh(user)
    return [
        RoleAssignment(role_code=a.role.code, scope_type=a.scope_type, scope_id=a.scope_id)
        for a in (user.role_assignments or [])
        if a.role is not None
    ]
