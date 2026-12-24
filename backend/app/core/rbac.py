"""Permission catalogue, built-in roles and data-scope helpers.

A user's effective permissions are the union of the permissions of every role
assigned to them. `users.is_superuser` remains a valid shortcut for "all
permissions, unrestricted scope" so existing deployments keep working.
"""
from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from fastapi import HTTPException, status
from sqlalchemy import Select, false, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.elements import ColumnElement

from app.models.models import Asset, Department, User
from app.models.rbac import Role, UserRole

# --------------------------------------------------------------------------- #
# Permission catalogue
# --------------------------------------------------------------------------- #
PERMISSIONS: dict[str, str] = {
    "assets:read": "查看资产",
    "assets:write": "新增/编辑资产",
    "assets:delete": "删除资产",
    "assets:import": "导入资产",
    "assets:export": "导出资产",
    "assets:assign": "资产分配/转移",
    "categories:read": "查看分类",
    "categories:write": "维护分类",
    "suppliers:read": "查看供应商",
    "suppliers:write": "维护供应商",
    "departments:read": "查看部门",
    "departments:write": "维护部门",
    "purchases:read": "查看采购申请",
    "purchases:create": "提交/维护采购申请",
    "purchases:approve": "审批采购申请",
    "purchases:purchase": "标记已采购并入库",
    "approvals:read": "查看审批实例",
    "approvals:act": "执行审批",
    "approvals:config": "配置审批流程",
    "transfers:read": "查看转移记录",
    "transfers:write": "执行资产转移",
    "maintenance:read": "查看维保记录与提醒",
    "maintenance:write": "维护维保记录",
    "depreciation:read": "查看折旧",
    "reports:read": "查看报表",
    "audit:read": "查看审计日志",
    "users:read": "查看用户",
    "users:write": "维护用户",
    "settings:read": "查看系统设置",
    "settings:write": "修改系统设置",
    "roles:read": "查看角色",
    "roles:write": "维护角色",
    "attachments:read": "查看资产附件",
    "attachments:write": "上传/删除资产附件",
    "disposals:read": "查看报废处置",
    "disposals:write": "发起/完成报废处置",
    "disposals:approve": "审批报废处置",
    "stocktakes:read": "查看盘点",
    "stocktakes:write": "发起/执行盘点",
    "depreciation:write": "生成折旧快照",
    "notifications:read": "查看通知配置与发送记录",
    "notifications:write": "修改通知配置并发送",
    "ai:use": "使用智能助手",
}

ALL_PERMISSIONS: frozenset[str] = frozenset(PERMISSIONS)

# --------------------------------------------------------------------------- #
# Built-in roles
# --------------------------------------------------------------------------- #
ROLE_DEFINITIONS: dict[str, dict] = {
    "admin": {
        "name": "系统管理员",
        "description": "拥有全部权限与全部数据范围",
        "permissions": sorted(ALL_PERMISSIONS),
    },
    "asset_manager": {
        "name": "资产管理员",
        "description": "负责资产、分类、供应商、转移、维保、盘点与报废的日常维护",
        "permissions": [
            "assets:read", "assets:write", "assets:delete", "assets:import",
            "assets:export", "assets:assign",
            "categories:read", "categories:write",
            "suppliers:read", "suppliers:write",
            "departments:read",
            # 领用/调拨/盘点/报废的表单需要选择使用人，只有 transfers:write
            # 而没有 users:read 会让这些下拉退化成手填 ID。
            "users:read",
            "purchases:read",
            "transfers:read", "transfers:write",
            "maintenance:read", "maintenance:write",
            "depreciation:read", "depreciation:write", "reports:read", "settings:read",
            "attachments:read", "attachments:write",
            "stocktakes:read", "stocktakes:write",
            "disposals:read", "disposals:write",
            "notifications:read", "ai:use",
        ],
    },
    "approver": {
        "name": "审批人",
        "description": "查看并处理采购与报废审批",
        "permissions": [
            "approvals:read", "approvals:act",
            "purchases:read", "purchases:approve",
            "disposals:read", "disposals:approve",
            "stocktakes:read",
            "assets:read", "departments:read", "reports:read",
        ],
    },
    "auditor": {
        "name": "审计员",
        "description": "全局只读，可查看审计日志、全部报表与盘点/报废记录",
        "permissions": [
            "audit:read", "reports:read", "depreciation:read",
            "assets:read", "purchases:read", "approvals:read",
            "maintenance:read", "transfers:read",
            "categories:read", "suppliers:read", "departments:read",
            "settings:read",
            "attachments:read", "stocktakes:read", "disposals:read",
            "notifications:read",
        ],
    },
    "viewer": {
        "name": "普通查看",
        "description": "只读查看资产与基础数据",
        "permissions": [
            "assets:read", "categories:read", "suppliers:read",
            "departments:read", "reports:read", "attachments:read",
        ],
    },
    "dept_owner": {
        "name": "部门负责人",
        "description": "查看本部门资产、发起采购与盘点（通常配合部门数据范围）",
        "permissions": [
            "assets:read", "categories:read", "departments:read",
            # 盘点登记需要选择「实盘使用人」
            "users:read",
            "purchases:read", "purchases:create",
            "maintenance:read", "reports:read",
            "attachments:read", "stocktakes:read", "stocktakes:write",
            "disposals:read", "ai:use",
        ],
    },
}

# Permissions that make a user "privileged" over other people's purchase data.
PRIVILEGED_PURCHASE_CODES: frozenset[str] = frozenset(
    {"purchases:approve", "purchases:purchase", "audit:read"}
)


@dataclass(frozen=True)
class PermissionContext:
    user_id: int
    is_superuser: bool
    roles: tuple[str, ...]
    permissions: frozenset[str]
    unrestricted: bool
    department_ids: frozenset[int]

    def has(self, code: str) -> bool:
        return self.is_superuser or code in self.permissions

    def has_any(self, *codes: str) -> bool:
        return self.is_superuser or any(c in self.permissions for c in codes)


async def load_permission_context(db: AsyncSession, user: User) -> PermissionContext:
    """Resolve roles, permissions and data scope for a user."""
    if user.is_superuser:
        return PermissionContext(
            user_id=user.id,
            is_superuser=True,
            roles=("admin",),
            permissions=ALL_PERMISSIONS,
            unrestricted=True,
            department_ids=frozenset(),
        )

    rows = (
        await db.execute(
            select(UserRole, Role)
            .join(Role, Role.id == UserRole.role_id)
            .where(UserRole.user_id == user.id)
        )
    ).all()

    roles: list[str] = []
    permissions: set[str] = set()
    unrestricted = False
    department_ids: set[int] = set()

    for assignment, role in rows:
        if role.code not in roles:
            roles.append(role.code)
        permissions.update(role.permissions or [])
        if assignment.scope_type == "global":
            unrestricted = True
        elif assignment.scope_type == "department" and assignment.scope_id is not None:
            department_ids.add(assignment.scope_id)

    return PermissionContext(
        user_id=user.id,
        is_superuser=False,
        roles=tuple(roles),
        permissions=frozenset(permissions),
        unrestricted=unrestricted,
        department_ids=frozenset(department_ids),
    )


async def department_scope_ids(db: AsyncSession, root_ids: Iterable[int]) -> list[int]:
    """Expand department ids to include every descendant (single recursive CTE)."""
    roots = [int(i) for i in root_ids]
    if not roots:
        return []
    cte = (
        select(Department.id)
        .where(Department.id.in_(roots))
        .cte(name="department_tree", recursive=True)
    )
    cte = cte.union_all(select(Department.id).join(cte, Department.parent_id == cte.c.id))
    result = await db.execute(select(cte.c.id))
    return [row[0] for row in result.all()]


async def asset_scope_condition(
    db: AsyncSession, ctx: PermissionContext
) -> ColumnElement[bool] | None:
    """SQL condition limiting assets to the caller's data scope.

    Returns None when the caller sees everything, or a condition that matches
    nothing when a scoped caller has no department assigned.
    """
    if ctx.unrestricted:
        return None
    ids = await department_scope_ids(db, ctx.department_ids)
    if not ids:
        return false()
    return Asset.department_id.in_(ids)


def apply_asset_scope(stmt: Select, condition: ColumnElement[bool] | None) -> Select:
    return stmt if condition is None else stmt.where(condition)


async def ensure_asset_visible(
    db: AsyncSession, ctx: PermissionContext, asset: Asset
) -> None:
    """404 (not 403) for out-of-scope assets so existence is not disclosed."""
    if ctx.unrestricted:
        return
    ids = await department_scope_ids(db, ctx.department_ids)
    if asset.department_id is None or asset.department_id not in ids:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="资产不存在")


def can_see_all_purchases(ctx: PermissionContext) -> bool:
    return ctx.is_superuser or bool(ctx.permissions & PRIVILEGED_PURCHASE_CODES)


def purchase_scope_condition(ctx: PermissionContext, model) -> ColumnElement[bool] | None:
    """Non-privileged users only see purchase requests they submitted."""
    if can_see_all_purchases(ctx):
        return None
    return or_(model.requester_id == ctx.user_id)


def context_from_user(user: User) -> PermissionContext:
    """Build a context from already-loaded role assignments (no extra query).

    Safe for list endpoints: `User.role_assignments` and `UserRole.role` are
    both loaded with `selectin`, so a page of users costs two extra queries in
    total rather than two per user.
    """
    if user.is_superuser:
        return PermissionContext(
            user_id=user.id,
            is_superuser=True,
            roles=("admin",),
            permissions=ALL_PERMISSIONS,
            unrestricted=True,
            department_ids=frozenset(),
        )

    roles: list[str] = []
    permissions: set[str] = set()
    unrestricted = False
    department_ids: set[int] = set()

    for assignment in user.role_assignments or []:
        role = assignment.role
        if role is None:
            continue
        if role.code not in roles:
            roles.append(role.code)
        permissions.update(role.permissions or [])
        if assignment.scope_type == "global":
            unrestricted = True
        elif assignment.scope_type == "department" and assignment.scope_id is not None:
            department_ids.add(assignment.scope_id)

    return PermissionContext(
        user_id=user.id,
        is_superuser=False,
        roles=tuple(roles),
        permissions=frozenset(permissions),
        unrestricted=unrestricted,
        department_ids=frozenset(department_ids),
    )