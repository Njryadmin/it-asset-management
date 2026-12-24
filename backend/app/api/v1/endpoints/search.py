"""Global search (assets, purchases, suppliers, departments, users).

The response is an **array of groups** ``[{"type": "assets", "items": [...]}]``:
the frontend response interceptor rewrites snake_case dictionary keys to
camelCase, so entity types travel as values and never as keys. A group the
caller may not read is left out entirely; a query shorter than two characters
returns the readable groups with empty item lists.

Matching uses ``ILIKE '%term%'`` (backed by the pg_trgm GIN indexes added in
migration 0003); ``%`` and ``_`` typed by the user are escaped so they are
matched literally.
"""
from __future__ import annotations

import enum
import logging
from typing import Any, Awaitable, Callable

from fastapi import APIRouter, Depends, Query
from sqlalchemy import or_, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import get_permission_context
from app.core.database import get_db
from app.core.rbac import (
    PermissionContext,
    apply_asset_scope,
    asset_scope_condition,
    purchase_scope_condition,
)
from app.models.models import Asset, Department, PurchaseRequest, Supplier, User

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/search", tags=["检索"])

MIN_QUERY_LENGTH = 2
_LIKE_ESCAPE = "\\"


def _escape_like(term: str) -> str:
    """Neutralise LIKE wildcards so the user's text is matched literally."""
    return (
        term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    )


def _pattern(term: str) -> str:
    return f"%{_escape_like(term)}%"


def _status_value(value: Any) -> Any:
    return value.value if isinstance(value, enum.Enum) else value


# --------------------------------------------------------------------------- #
# Per-entity searches
# --------------------------------------------------------------------------- #
async def _search_assets(
    db: AsyncSession, ctx: PermissionContext, pattern: str, limit: int
) -> list[dict[str, Any]]:
    stmt = (
        select(Asset, Department.name)
        .outerjoin(Department, Department.id == Asset.department_id)
        .where(
            or_(
                Asset.name.ilike(pattern, escape=_LIKE_ESCAPE),
                Asset.asset_code.ilike(pattern, escape=_LIKE_ESCAPE),
                Asset.serial_number.ilike(pattern, escape=_LIKE_ESCAPE),
                Asset.brand.ilike(pattern, escape=_LIKE_ESCAPE),
                Asset.model.ilike(pattern, escape=_LIKE_ESCAPE),
            )
        )
        .order_by(Asset.asset_code, Asset.id)
        .limit(limit)
    )
    stmt = apply_asset_scope(stmt, await asset_scope_condition(db, ctx))
    rows = (await db.execute(stmt)).all()
    return [
        {
            "id": asset.id,
            "assetCode": asset.asset_code,
            "name": asset.name,
            "status": _status_value(asset.status),
            "departmentName": department_name,
        }
        for asset, department_name in rows
    ]


async def _search_purchases(
    db: AsyncSession, ctx: PermissionContext, pattern: str, limit: int
) -> list[dict[str, Any]]:
    stmt = (
        select(PurchaseRequest)
        .where(PurchaseRequest.title.ilike(pattern, escape=_LIKE_ESCAPE))
        .order_by(PurchaseRequest.id.desc())
        .limit(limit)
    )
    scope = purchase_scope_condition(ctx, PurchaseRequest)
    if scope is not None:
        stmt = stmt.where(scope)
    rows = (await db.execute(stmt)).scalars().all()
    return [
        {"id": item.id, "title": item.title, "status": _status_value(item.status)}
        for item in rows
    ]


async def _search_suppliers(
    db: AsyncSession, ctx: PermissionContext, pattern: str, limit: int
) -> list[dict[str, Any]]:
    stmt = (
        select(Supplier)
        .where(
            or_(
                Supplier.name.ilike(pattern, escape=_LIKE_ESCAPE),
                Supplier.code.ilike(pattern, escape=_LIKE_ESCAPE),
            )
        )
        .order_by(Supplier.name, Supplier.id)
        .limit(limit)
    )
    rows = (await db.execute(stmt)).scalars().all()
    return [{"id": item.id, "name": item.name} for item in rows]


async def _search_departments(
    db: AsyncSession, ctx: PermissionContext, pattern: str, limit: int
) -> list[dict[str, Any]]:
    stmt = (
        select(Department)
        .where(
            or_(
                Department.name.ilike(pattern, escape=_LIKE_ESCAPE),
                Department.code.ilike(pattern, escape=_LIKE_ESCAPE),
            )
        )
        .order_by(Department.name, Department.id)
        .limit(limit)
    )
    rows = (await db.execute(stmt)).scalars().all()
    return [{"id": item.id, "name": item.name} for item in rows]


async def _search_users(
    db: AsyncSession, ctx: PermissionContext, pattern: str, limit: int
) -> list[dict[str, Any]]:
    stmt = (
        select(User)
        .where(
            User.deleted_at.is_(None),
            or_(
                User.username.ilike(pattern, escape=_LIKE_ESCAPE),
                User.full_name.ilike(pattern, escape=_LIKE_ESCAPE),
            ),
        )
        .order_by(User.username, User.id)
        .limit(limit)
    )
    rows = (await db.execute(stmt)).scalars().all()
    return [
        {"id": item.id, "username": item.username, "fullName": item.full_name}
        for item in rows
    ]


SearchFn = Callable[
    [AsyncSession, PermissionContext, str, int], Awaitable[list[dict[str, Any]]]
]

# (group type, required permission, searcher) — order defines the response order.
_GROUPS: tuple[tuple[str, str, SearchFn], ...] = (
    ("assets", "assets:read", _search_assets),
    ("purchases", "purchases:read", _search_purchases),
    ("suppliers", "suppliers:read", _search_suppliers),
    ("departments", "departments:read", _search_departments),
    ("users", "users:read", _search_users),
)


# --------------------------------------------------------------------------- #
# Endpoint
# --------------------------------------------------------------------------- #
@router.get("")
async def global_search(
    q: str = Query(default="", max_length=100, description="关键词，至少 2 个字符"),
    limit: int = Query(default=10, ge=1, le=50, description="每组最多返回条数"),
    db: AsyncSession = Depends(get_db),
    ctx: PermissionContext = Depends(get_permission_context),
) -> list[dict[str, Any]]:
    """全局搜索：返回调用者有权查看的分组，无权限的分组不返回"""
    term = (q or "").strip()
    groups: list[dict[str, Any]] = []

    for group_type, permission, searcher in _GROUPS:
        if not ctx.has(permission):
            continue  # 无权限：整组不返回
        if len(term) < MIN_QUERY_LENGTH:
            groups.append({"type": group_type, "items": []})
            continue
        try:
            # A missing / broken table must not take the other groups down, and
            # the savepoint keeps the request transaction usable afterwards.
            async with db.begin_nested():
                items = await searcher(db, ctx, _pattern(term), limit)
        except SQLAlchemyError as exc:
            logger.warning("全局搜索分组 %s 查询失败：%s", group_type, exc)
            items = []
        groups.append({"type": group_type, "items": items})

    return groups
