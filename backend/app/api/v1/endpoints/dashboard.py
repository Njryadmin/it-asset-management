"""Dashboard statistics.

Every count excludes soft-deleted rows, asset numbers are restricted to the
caller's data scope, and purchase requests are only visible beyond the caller's
own submissions when the caller may see all purchases.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import get_current_active_user, get_permission_context
from app.core.database import get_db
from app.core.rbac import PermissionContext, asset_scope_condition, purchase_scope_condition
from app.models import (
    Asset,
    Category,
    Department,
    PurchaseRequest,
    PurchaseRequestStatus,
    Supplier,
    User,
)
from app.schemas.schemas import DashboardStats

router = APIRouter(prefix="/dashboard", tags=["仪表盘"])


def _to_camel(snake_str: str) -> str:
    parts = snake_str.split("_")
    return parts[0] + "".join(part.capitalize() for part in parts[1:])


@router.get("/stats", response_model=DashboardStats)
async def get_dashboard_stats(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
    ctx: PermissionContext = Depends(get_permission_context),
):
    asset_conditions = [Asset.deleted_at.is_(None)]
    asset_scope = await asset_scope_condition(db, ctx)
    if asset_scope is not None:
        asset_conditions.append(asset_scope)

    purchase_conditions = []
    purchase_scope = purchase_scope_condition(ctx, PurchaseRequest)
    if purchase_scope is not None:
        purchase_conditions.append(purchase_scope)

    total_assets = int(
        await db.scalar(select(func.count(Asset.id)).where(*asset_conditions)) or 0
    )
    total_categories = int(await db.scalar(select(func.count(Category.id))) or 0)
    total_suppliers = int(await db.scalar(select(func.count(Supplier.id))) or 0)
    total_departments = int(await db.scalar(select(func.count(Department.id))) or 0)
    total_users = int(
        await db.scalar(select(func.count(User.id)).where(User.deleted_at.is_(None))) or 0
    )
    total_purchase_requests = int(
        await db.scalar(
            select(func.count(PurchaseRequest.id)).where(*purchase_conditions)
        )
        or 0
    )

    # Assets by status (keys converted to camelCase for the frontend)
    count_expr = func.count(Asset.id)
    status_result = await db.execute(
        select(Asset.status, count_expr)
        .where(*asset_conditions)
        .group_by(Asset.status)
        .order_by(Asset.status)
    )
    assets_by_status = {
        _to_camel(row[0].value if hasattr(row[0], "value") else str(row[0])): int(row[1])
        for row in status_result.all()
    }

    # Assets by category
    category_result = await db.execute(
        select(Category.name, count_expr)
        .join(Asset, Asset.category_id == Category.id)
        .where(*asset_conditions)
        .group_by(Category.id, Category.name)
        .order_by(count_expr.desc(), Category.name)
    )
    assets_by_category = {str(row[0]): int(row[1]) for row in category_result.all()}

    # Recent assets (last 10)
    recent_result = await db.execute(
        select(Asset)
        .where(*asset_conditions)
        .order_by(Asset.created_at.desc(), Asset.id.desc())
        .limit(10)
    )
    recent_assets = recent_result.scalars().all()

    # Pending purchase requests the caller is allowed to see
    pending_result = await db.execute(
        select(PurchaseRequest)
        .where(
            PurchaseRequest.status == PurchaseRequestStatus.PENDING,
            *purchase_conditions,
        )
        .order_by(PurchaseRequest.created_at.desc(), PurchaseRequest.id.desc())
        .limit(10)
    )
    pending_purchase_requests = pending_result.scalars().all()

    return DashboardStats(
        total_assets=total_assets,
        total_categories=total_categories,
        total_suppliers=total_suppliers,
        total_departments=total_departments,
        total_users=total_users,
        total_purchase_requests=total_purchase_requests,
        assets_by_status=assets_by_status,
        assets_by_category=assets_by_category,
        recent_assets=recent_assets,
        pending_purchase_requests=pending_purchase_requests,
    )
