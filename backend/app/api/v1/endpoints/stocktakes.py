"""Stocktake (inventory count) endpoints.

    draft -> in_progress -> completed
    draft | in_progress -> cancelled

Creating a stocktake snapshots the expected state of every asset in scope.
Item listings, statistics and item checks are all limited to the caller's asset
data scope, so a department-scoped user never sees another department's assets.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import get_current_active_user, get_permission_context
from app.core.database import get_db
from app.core.rbac import PermissionContext, asset_scope_condition, ensure_asset_visible
from app.models.lifecycle import Stocktake, StocktakeItem
from app.models.models import Asset, Category, Department, User
from app.schemas.lifecycle import (
    StocktakeCreate,
    StocktakeItemListResponse,
    StocktakeItemResponse,
    StocktakeItemUpdate,
    StocktakeListResponse,
    StocktakeResponse,
    StocktakeStats,
)
from app.services import stocktake_service

router = APIRouter(prefix="/stocktakes", tags=["资产盘点"])


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #
def _label(user: User) -> str | None:
    return user.full_name or user.username


async def _get_stocktake_or_404(db: AsyncSession, stocktake_id: int) -> Stocktake:
    stocktake = await db.scalar(select(Stocktake).where(Stocktake.id == stocktake_id))
    if stocktake is None:
        raise HTTPException(status_code=404, detail="盘点单不存在")
    return stocktake


async def _user_names(db: AsyncSession, user_ids: set[int]) -> dict[int, str]:
    ids = {i for i in user_ids if i is not None}
    if not ids:
        return {}
    rows = await db.execute(
        select(User.id, User.full_name, User.username).where(User.id.in_(ids))
    )
    return {row.id: (row.full_name or row.username) for row in rows.all()}


async def _department_names(db: AsyncSession, department_ids: set[int]) -> dict[int, str]:
    ids = {i for i in department_ids if i is not None}
    if not ids:
        return {}
    rows = await db.execute(select(Department.id, Department.name).where(Department.id.in_(ids)))
    return {row.id: row.name for row in rows.all()}


async def _scope_name_map(db: AsyncSession, stocktakes) -> dict[int, str | None]:
    """Resolve ``scope_id`` to a display name in two queries (no N+1).

    ``scope_type == "all"`` maps to ``None``; a deleted department/category also
    maps to ``None`` so the frontend can fall back to ``#id``.
    """
    department_ids = {
        row.scope_id
        for row in stocktakes
        if row.scope_type == "department" and row.scope_id is not None
    }
    category_ids = {
        row.scope_id
        for row in stocktakes
        if row.scope_type == "category" and row.scope_id is not None
    }
    names: dict[tuple[str, int], str] = {}
    if department_ids:
        rows = await db.execute(
            select(Department.id, Department.name).where(Department.id.in_(department_ids))
        )
        names.update({("department", row.id): row.name for row in rows.all()})
    if category_ids:
        rows = await db.execute(
            select(Category.id, Category.name).where(Category.id.in_(category_ids))
        )
        names.update({("category", row.id): row.name for row in rows.all()})
    return {
        row.id: names.get((row.scope_type, row.scope_id))
        for row in stocktakes
        if row.scope_type in ("department", "category")
    }


def _present_stocktake(
    stocktake: Stocktake,
    *,
    stats: dict[str, int] | None = None,
    item_count: int | None = None,
    creator_name: str | None = None,
    scope_name: str | None = None,
) -> StocktakeResponse:
    resolved_count = item_count
    if resolved_count is None:
        resolved_count = (stats or {}).get("total", 0)
    return StocktakeResponse(
        id=stocktake.id,
        code=stocktake.code,
        name=stocktake.name,
        scope_type=stocktake.scope_type,
        scope_id=stocktake.scope_id,
        scope_name=scope_name,
        status=stocktake.status,
        note=stocktake.note,
        item_count=resolved_count,
        created_by=stocktake.created_by,
        creator_name=creator_name,
        started_at=stocktake.started_at,
        completed_at=stocktake.completed_at,
        created_at=stocktake.created_at,
        stats=StocktakeStats(**stats) if stats is not None else None,
    )


def _present_item(
    item: StocktakeItem,
    *,
    asset_name: str | None,
    asset_code: str | None,
    users: dict[int, str],
    departments: dict[int, str],
) -> StocktakeItemResponse:
    return StocktakeItemResponse(
        id=item.id,
        stocktake_id=item.stocktake_id,
        asset_id=item.asset_id,
        asset_name=asset_name,
        asset_code=asset_code,
        expected_status=item.expected_status,
        expected_department_id=item.expected_department_id,
        expected_department_name=departments.get(item.expected_department_id),
        expected_user_id=item.expected_user_id,
        expected_user_name=users.get(item.expected_user_id),
        actual_status=item.actual_status,
        actual_department_id=item.actual_department_id,
        actual_department_name=departments.get(item.actual_department_id),
        actual_user_id=item.actual_user_id,
        actual_user_name=users.get(item.actual_user_id),
        result=item.result,
        note=item.note,
        checked_by=item.checked_by,
        checked_by_name=users.get(item.checked_by),
        checked_at=item.checked_at,
    )


# --------------------------------------------------------------------------- #
# Endpoints
# --------------------------------------------------------------------------- #
@router.post("", response_model=StocktakeResponse, status_code=201)
async def create_stocktake(
    payload: StocktakeCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
    ctx: PermissionContext = Depends(get_permission_context),
):
    """创建盘点单并立即按范围生成明细（all / department / category）"""
    stocktake, item_count = await stocktake_service.create_stocktake(
        db, payload=payload, actor=current_user
    )
    await db.commit()
    await db.refresh(stocktake)
    scope_names = await _scope_name_map(db, [stocktake])
    return _present_stocktake(
        stocktake,
        item_count=item_count,
        creator_name=_label(current_user),
        scope_name=scope_names.get(stocktake.id),
    )


@router.get("", response_model=StocktakeListResponse)
async def list_stocktakes(
    status_filter: str | None = Query(default=None, alias="status", max_length=20),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
    ctx: PermissionContext = Depends(get_permission_context),
):
    """盘点单列表（分页，每单带统计）"""
    clauses: list = []
    if status_filter:
        if status_filter not in stocktake_service.STATUSES:
            raise HTTPException(status_code=422, detail=f"无效的状态：{status_filter}")
        clauses.append(Stocktake.status == status_filter)

    total = int(
        await db.scalar(select(func.count(Stocktake.id)).where(*clauses)) or 0
    )
    rows = (
        await db.execute(
            select(Stocktake)
            .where(*clauses)
            .order_by(Stocktake.created_at.desc(), Stocktake.id.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    ).scalars().all()

    scope = await asset_scope_condition(db, ctx)
    stats_map = await stocktake_service.stats_by_stocktake(
        db, [row.id for row in rows], scope
    )
    names = await _user_names(db, {row.created_by for row in rows})
    scope_names = await _scope_name_map(db, rows)

    return {
        "total": total,
        "items": [
            _present_stocktake(
                row,
                stats=stats_map.get(row.id, dict(stocktake_service.EMPTY_STATS)),
                creator_name=names.get(row.created_by),
                scope_name=scope_names.get(row.id),
            )
            for row in rows
        ],
    }


@router.get("/{stocktake_id}", response_model=StocktakeResponse)
async def get_stocktake(
    stocktake_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
    ctx: PermissionContext = Depends(get_permission_context),
):
    """盘点单详情 + 统计"""
    stocktake = await _get_stocktake_or_404(db, stocktake_id)
    scope = await asset_scope_condition(db, ctx)
    stats = await stocktake_service.stocktake_stats(db, stocktake.id, scope)
    names = await _user_names(db, {stocktake.created_by})
    scope_names = await _scope_name_map(db, [stocktake])
    return _present_stocktake(
        stocktake,
        stats=stats,
        creator_name=names.get(stocktake.created_by),
        scope_name=scope_names.get(stocktake.id),
    )


@router.get("/{stocktake_id}/items", response_model=StocktakeItemListResponse)
async def list_stocktake_items(
    stocktake_id: int,
    result_filter: str | None = Query(default=None, alias="result", max_length=20),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
    ctx: PermissionContext = Depends(get_permission_context),
):
    """盘点明细（分页，带资产名/编码/部门名/使用人名）"""
    stocktake = await _get_stocktake_or_404(db, stocktake_id)
    conditions: list = [
        StocktakeItem.stocktake_id == stocktake.id,
        Asset.deleted_at.is_(None),
    ]
    if result_filter:
        if result_filter not in stocktake_service.RESULTS:
            raise HTTPException(status_code=422, detail=f"无效的盘点结果：{result_filter}")
        conditions.append(StocktakeItem.result == result_filter)
    scope = await asset_scope_condition(db, ctx)
    if scope is not None:
        conditions.append(scope)

    total = int(
        await db.scalar(
            select(func.count(StocktakeItem.id))
            .join(Asset, Asset.id == StocktakeItem.asset_id)
            .where(*conditions)
        )
        or 0
    )
    rows = (
        await db.execute(
            select(StocktakeItem, Asset.name, Asset.asset_code)
            .join(Asset, Asset.id == StocktakeItem.asset_id)
            .where(*conditions)
            .order_by(StocktakeItem.id)
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    ).all()

    user_ids: set[int] = set()
    department_ids: set[int] = set()
    for item, _name, _code in rows:
        user_ids.update({item.expected_user_id, item.actual_user_id, item.checked_by})
        department_ids.update({item.expected_department_id, item.actual_department_id})
    users = await _user_names(db, user_ids)
    departments = await _department_names(db, department_ids)

    return {
        "total": total,
        "items": [
            _present_item(
                item,
                asset_name=asset_name,
                asset_code=asset_code,
                users=users,
                departments=departments,
            )
            for item, asset_name, asset_code in rows
        ],
    }


@router.put("/{stocktake_id}/items/{item_id}", response_model=StocktakeItemResponse)
async def update_stocktake_item(
    stocktake_id: int,
    item_id: int,
    payload: StocktakeItemUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
    ctx: PermissionContext = Depends(get_permission_context),
):
    """登记盘点结果（仅 draft / in_progress 可改）"""
    stocktake = await _get_stocktake_or_404(db, stocktake_id)
    item = await db.scalar(
        select(StocktakeItem).where(
            StocktakeItem.id == item_id, StocktakeItem.stocktake_id == stocktake.id
        )
    )
    if item is None:
        raise HTTPException(status_code=404, detail="盘点明细不存在")
    asset = await db.scalar(select(Asset).where(Asset.id == item.asset_id))
    if asset is None:
        raise HTTPException(status_code=404, detail="盘点明细不存在")
    await ensure_asset_visible(db, ctx, asset)

    await stocktake_service.update_item(
        db,
        stocktake=stocktake,
        item=item,
        payload=payload,
        actor=current_user,
        asset=asset,
    )
    await db.commit()
    await db.refresh(item)

    users = await _user_names(
        db, {item.expected_user_id, item.actual_user_id, item.checked_by}
    )
    departments = await _department_names(
        db, {item.expected_department_id, item.actual_department_id}
    )
    return _present_item(
        item,
        asset_name=asset.name,
        asset_code=asset.asset_code,
        users=users,
        departments=departments,
    )


@router.post("/{stocktake_id}/start", response_model=StocktakeResponse)
async def start_stocktake(
    stocktake_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
    ctx: PermissionContext = Depends(get_permission_context),
):
    """开始盘点（draft → in_progress）"""
    stocktake = await _get_stocktake_or_404(db, stocktake_id)
    await stocktake_service.start_stocktake(db, stocktake, current_user)
    await db.commit()
    await db.refresh(stocktake)
    scope = await asset_scope_condition(db, ctx)
    stats = await stocktake_service.stocktake_stats(db, stocktake.id, scope)
    names = await _user_names(db, {stocktake.created_by})
    scope_names = await _scope_name_map(db, [stocktake])
    return _present_stocktake(
        stocktake,
        stats=stats,
        creator_name=names.get(stocktake.created_by),
        scope_name=scope_names.get(stocktake.id),
    )


@router.post("/{stocktake_id}/complete", response_model=StocktakeResponse)
async def complete_stocktake(
    stocktake_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
    ctx: PermissionContext = Depends(get_permission_context),
):
    """完成盘点（in_progress → completed），回写资产最近盘点时间并返回统计"""
    stocktake = await _get_stocktake_or_404(db, stocktake_id)
    await stocktake_service.complete_stocktake(db, stocktake, current_user)
    await db.commit()
    await db.refresh(stocktake)
    scope = await asset_scope_condition(db, ctx)
    stats = await stocktake_service.stocktake_stats(db, stocktake.id, scope)
    names = await _user_names(db, {stocktake.created_by})
    scope_names = await _scope_name_map(db, [stocktake])
    return _present_stocktake(
        stocktake,
        stats=stats,
        creator_name=names.get(stocktake.created_by),
        scope_name=scope_names.get(stocktake.id),
    )


@router.post("/{stocktake_id}/cancel", response_model=StocktakeResponse)
async def cancel_stocktake(
    stocktake_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
    ctx: PermissionContext = Depends(get_permission_context),
):
    """取消盘点（draft / in_progress → cancelled）"""
    stocktake = await _get_stocktake_or_404(db, stocktake_id)
    await stocktake_service.cancel_stocktake(db, stocktake, current_user)
    await db.commit()
    await db.refresh(stocktake)
    scope = await asset_scope_condition(db, ctx)
    stats = await stocktake_service.stocktake_stats(db, stocktake.id, scope)
    names = await _user_names(db, {stocktake.created_by})
    scope_names = await _scope_name_map(db, [stocktake])
    return _present_stocktake(
        stocktake,
        stats=stats,
        creator_name=names.get(stocktake.created_by),
        scope_name=scope_names.get(stocktake.id),
    )
