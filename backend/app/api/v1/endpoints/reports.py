"""Report endpoints.

All aggregates run in SQL (never a Python-side sum over money), every asset
query excludes soft-deleted rows and is restricted to the caller's data scope,
and month buckets are built from timezone-aware UTC timestamps.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Optional

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import get_current_active_user, get_permission_context
from app.core.database import get_db
from app.core.rbac import PermissionContext, asset_scope_condition, purchase_scope_condition
from app.models import (
    Asset,
    AssetStatus,
    Category,
    Department,
    PurchaseRequest,
    Supplier,
    User,
)

router = APIRouter(prefix="/reports", tags=["报表"])


class DistributionItem(BaseModel):
    name: str
    value: int


class AssetSummaryResponse(BaseModel):
    total: int
    by_status: dict
    by_category: list[DistributionItem]
    by_department: list[DistributionItem]
    by_importance: dict
    this_month_new: int
    this_month_retired: int


class DistributionResponse(BaseModel):
    by_category: list[DistributionItem]
    by_status: list[DistributionItem]
    by_department: list[DistributionItem]
    by_importance: list[DistributionItem]


class TrendItem(BaseModel):
    month: str
    added: int
    retired: int


class TrendResponse(BaseModel):
    items: list[TrendItem]


class PurchaseSummaryResponse(BaseModel):
    total_count: int
    total_amount: float
    by_status: dict
    by_supplier: list[DistributionItem]
    this_month_count: int
    this_month_amount: float


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #
def _money(value: object) -> float:
    """Decimal -> JSON number, rounded once at the boundary."""
    if value is None:
        return 0.0
    if not isinstance(value, Decimal):
        value = Decimal(str(value))
    return float(round(value, 2))


def _month_start(reference: datetime) -> datetime:
    return reference.replace(day=1, hour=0, minute=0, second=0, microsecond=0)


def _shift_month(value: datetime, months: int) -> datetime:
    """Shift a first-of-month timestamp by whole months (keeps tzinfo)."""
    index = value.year * 12 + (value.month - 1) + months
    return value.replace(year=index // 12, month=index % 12 + 1)


def _as_utc(value: datetime) -> datetime:
    return value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)


async def _asset_conditions(
    db: AsyncSession,
    ctx: PermissionContext,
    department_id: int | None,
    category_id: int | None,
    start_date: date | None,
    end_date: date | None,
) -> list:
    conditions = [Asset.deleted_at.is_(None)]
    scope = await asset_scope_condition(db, ctx)
    if scope is not None:
        conditions.append(scope)
    if department_id is not None:
        conditions.append(Asset.department_id == department_id)
    if category_id is not None:
        conditions.append(Asset.category_id == category_id)
    if start_date is not None:
        conditions.append(Asset.purchase_date >= start_date)
    if end_date is not None:
        conditions.append(Asset.purchase_date <= end_date)
    return conditions


def _purchase_conditions(
    ctx: PermissionContext,
    start_date: datetime | None,
    end_date: datetime | None,
    category_id: int | None,
) -> list:
    conditions = []
    scope = purchase_scope_condition(ctx, PurchaseRequest)
    if scope is not None:
        conditions.append(scope)
    if category_id is not None:
        conditions.append(PurchaseRequest.category_id == category_id)
    if start_date is not None:
        conditions.append(PurchaseRequest.created_at >= _as_utc(start_date))
    if end_date is not None:
        end = _as_utc(end_date)
        if (end.hour, end.minute, end.second, end.microsecond) == (0, 0, 0, 0):
            # A date-only bound covers the whole day.
            conditions.append(PurchaseRequest.created_at < end + timedelta(days=1))
        else:
            conditions.append(PurchaseRequest.created_at <= end)
    return conditions


def _purchase_amount_expr():
    """Total of a purchase request: the actual price once known, else the estimate."""
    return func.coalesce(
        func.sum(func.coalesce(PurchaseRequest.actual_price, PurchaseRequest.estimated_price)),
        0,
    )


# --------------------------------------------------------------------------- #
# Endpoints
# --------------------------------------------------------------------------- #
@router.get("/assets/summary", response_model=AssetSummaryResponse)
async def get_asset_summary(
    department_id: Optional[int] = None,
    category_id: Optional[int] = None,
    start_date: Optional[date] = Query(None, description="购买日期起 YYYY-MM-DD"),
    end_date: Optional[date] = Query(None, description="购买日期止 YYYY-MM-DD"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
    ctx: PermissionContext = Depends(get_permission_context),
):
    conditions = await _asset_conditions(
        db, ctx, department_id, category_id, start_date, end_date
    )

    total = int(await db.scalar(select(func.count(Asset.id)).where(*conditions)) or 0)

    status_result = await db.execute(
        select(Asset.status, func.count(Asset.id))
        .where(*conditions)
        .group_by(Asset.status)
        .order_by(Asset.status)
    )
    by_status = {str(row[0].value): row[1] for row in status_result.all()}

    count_expr = func.count(Asset.id)
    cat_result = await db.execute(
        select(Category.name, count_expr)
        .join(Asset, Asset.category_id == Category.id)
        .where(*conditions)
        .group_by(Category.id, Category.name)
        .order_by(count_expr.desc(), Category.name)
    )
    by_category = [DistributionItem(name=str(row[0]), value=int(row[1])) for row in cat_result.all()]

    dept_result = await db.execute(
        select(Department.name, count_expr)
        .join(Asset, Asset.department_id == Department.id)
        .where(*conditions)
        .group_by(Department.id, Department.name)
        .order_by(count_expr.desc(), Department.name)
    )
    by_department = [
        DistributionItem(name=str(row[0]), value=int(row[1])) for row in dept_result.all()
    ]

    imp_result = await db.execute(
        select(Asset.importance_level, count_expr)
        .where(*conditions, Asset.importance_level.isnot(None))
        .group_by(Asset.importance_level)
        .order_by(Asset.importance_level)
    )
    by_importance = {str(row[0] or "未分类"): int(row[1]) for row in imp_result.all()}

    now = datetime.now(timezone.utc)
    month_start = _month_start(now)
    next_month_start = _shift_month(month_start, 1)

    this_month_new = int(
        await db.scalar(
            select(func.count(Asset.id)).where(
                *conditions,
                Asset.created_at >= month_start,
                Asset.created_at < next_month_start,
            )
        )
        or 0
    )
    this_month_retired = int(
        await db.scalar(
            select(func.count(Asset.id)).where(
                *conditions,
                Asset.status == AssetStatus.RETIRED,
                Asset.updated_at >= month_start,
                Asset.updated_at < next_month_start,
            )
        )
        or 0
    )

    return AssetSummaryResponse(
        total=total,
        by_status=by_status,
        by_category=by_category,
        by_department=by_department,
        by_importance=by_importance,
        this_month_new=this_month_new,
        this_month_retired=this_month_retired,
    )


@router.get("/assets/distribution", response_model=DistributionResponse)
async def get_asset_distribution(
    department_id: Optional[int] = None,
    category_id: Optional[int] = None,
    start_date: Optional[date] = Query(None, description="购买日期起 YYYY-MM-DD"),
    end_date: Optional[date] = Query(None, description="购买日期止 YYYY-MM-DD"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
    ctx: PermissionContext = Depends(get_permission_context),
):
    conditions = await _asset_conditions(
        db, ctx, department_id, category_id, start_date, end_date
    )
    count_expr = func.count(Asset.id)

    cat_result = await db.execute(
        select(Category.name, count_expr)
        .join(Asset, Asset.category_id == Category.id)
        .where(*conditions)
        .group_by(Category.id, Category.name)
        .order_by(count_expr.desc(), Category.name)
    )
    by_category = [DistributionItem(name=str(row[0]), value=int(row[1])) for row in cat_result.all()]

    status_result = await db.execute(
        select(Asset.status, count_expr)
        .where(*conditions)
        .group_by(Asset.status)
        .order_by(Asset.status)
    )
    by_status = [
        DistributionItem(name=str(row[0].value), value=int(row[1])) for row in status_result.all()
    ]

    dept_result = await db.execute(
        select(Department.name, count_expr)
        .join(Asset, Asset.department_id == Department.id)
        .where(*conditions)
        .group_by(Department.id, Department.name)
        .order_by(count_expr.desc(), Department.name)
    )
    by_department = [
        DistributionItem(name=str(row[0]), value=int(row[1])) for row in dept_result.all()
    ]

    imp_result = await db.execute(
        select(Asset.importance_level, count_expr)
        .where(*conditions, Asset.importance_level.isnot(None))
        .group_by(Asset.importance_level)
        .order_by(Asset.importance_level)
    )
    by_importance = [
        DistributionItem(name=str(row[0] or "未分类"), value=int(row[1])) for row in imp_result.all()
    ]

    return DistributionResponse(
        by_category=by_category,
        by_status=by_status,
        by_department=by_department,
        by_importance=by_importance,
    )


@router.get("/assets/trend", response_model=TrendResponse)
async def get_asset_trend(
    months: int = Query(6, ge=1, le=24),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
    ctx: PermissionContext = Depends(get_permission_context),
):
    conditions = [Asset.deleted_at.is_(None)]
    scope = await asset_scope_condition(db, ctx)
    if scope is not None:
        conditions.append(scope)

    cursor = _shift_month(_month_start(datetime.now(timezone.utc)), -(months - 1))
    items: list[TrendItem] = []
    for _ in range(months):
        start = cursor
        next_start = _shift_month(start, 1)
        row = (
            await db.execute(
                select(
                    func.count(Asset.id).filter(
                        Asset.created_at >= start, Asset.created_at < next_start
                    ),
                    func.count(Asset.id).filter(
                        Asset.status == AssetStatus.RETIRED,
                        Asset.updated_at >= start,
                        Asset.updated_at < next_start,
                    ),
                ).where(*conditions)
            )
        ).one()
        items.append(
            TrendItem(
                month=f"{start.year}-{start.month:02d}",
                added=int(row[0] or 0),
                retired=int(row[1] or 0),
            )
        )
        cursor = next_start

    return TrendResponse(items=items)


@router.get("/purchases/summary", response_model=PurchaseSummaryResponse)
async def get_purchase_summary(
    start_date: Optional[datetime] = Query(None, description="创建时间起"),
    end_date: Optional[datetime] = Query(None, description="创建时间止"),
    category_id: Optional[int] = Query(None, description="分类ID"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
    ctx: PermissionContext = Depends(get_permission_context),
):
    conditions = _purchase_conditions(ctx, start_date, end_date, category_id)

    total_row = (
        await db.execute(
            select(func.count(PurchaseRequest.id), _purchase_amount_expr()).where(*conditions)
        )
    ).one()
    total_count = int(total_row[0] or 0)
    total_amount = total_row[1]

    status_result = await db.execute(
        select(PurchaseRequest.status, func.count(PurchaseRequest.id))
        .where(*conditions)
        .group_by(PurchaseRequest.status)
        .order_by(PurchaseRequest.status)
    )
    by_status = {str(row[0].value): int(row[1]) for row in status_result.all()}

    count_expr = func.count(PurchaseRequest.id)
    supplier_result = await db.execute(
        select(Supplier.name, count_expr)
        .join(Supplier, PurchaseRequest.supplier_id == Supplier.id)
        .where(*conditions)
        .group_by(Supplier.id, Supplier.name)
        .order_by(count_expr.desc(), Supplier.name)
        .limit(10)
    )
    by_supplier = [DistributionItem(name=str(row[0]), value=int(row[1])) for row in supplier_result.all()]

    month_start = _month_start(datetime.now(timezone.utc))
    next_month_start = _shift_month(month_start, 1)
    month_row = (
        await db.execute(
            select(func.count(PurchaseRequest.id), _purchase_amount_expr()).where(
                *conditions,
                PurchaseRequest.created_at >= month_start,
                PurchaseRequest.created_at < next_month_start,
            )
        )
    ).one()

    return PurchaseSummaryResponse(
        total_count=total_count,
        total_amount=_money(total_amount),
        by_status=by_status,
        by_supplier=by_supplier,
        this_month_count=int(month_row[0] or 0),
        this_month_amount=_money(month_row[1]),
    )
