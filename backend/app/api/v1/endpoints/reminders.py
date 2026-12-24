"""Reminder endpoints (warranty expiry / maintenance due).

`assets.warranty_expire_date` and `next_maintenance_date` are `DATE` columns and
`today` is a plain `date`, so the comparisons and `(expire - today).days` never
mix a tz-aware datetime with a date. All three endpoints share the same
filters (soft-deleted assets excluded, only in_use/idle assets, caller's data
scope) so the summary always agrees with the two lists.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import get_permission_context
from app.core.database import get_db
from app.core.rbac import PermissionContext, asset_scope_condition
from app.models import Asset, AssetMaintenanceLog, AssetStatus

router = APIRouter(prefix="/reminders", tags=["提醒"])

_ACTIVE_STATUSES = (AssetStatus.IN_USE, AssetStatus.IDLE)
_MAX_REMINDER_ROWS = 500


def _today() -> date:
    """UTC "today" as a plain date, comparable with the DATE columns."""
    return datetime.now(timezone.utc).date()


def _as_date(value: date | datetime | None) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    return value


async def _warranty_conditions(
    db: AsyncSession, ctx: PermissionContext, today: date, threshold: date
) -> list:
    conditions = [
        Asset.deleted_at.is_(None),
        Asset.warranty_expire_date.isnot(None),
        Asset.warranty_expire_date >= today,
        Asset.warranty_expire_date <= threshold,
        Asset.status.in_(_ACTIVE_STATUSES),
    ]
    scope = await asset_scope_condition(db, ctx)
    if scope is not None:
        conditions.append(scope)
    return conditions


async def _maintenance_conditions(
    db: AsyncSession, ctx: PermissionContext, today: date, threshold: date
) -> list:
    conditions = [
        Asset.deleted_at.is_(None),
        AssetMaintenanceLog.next_maintenance_date.isnot(None),
        AssetMaintenanceLog.next_maintenance_date >= today,
        AssetMaintenanceLog.next_maintenance_date <= threshold,
        Asset.status.in_(_ACTIVE_STATUSES),
    ]
    scope = await asset_scope_condition(db, ctx)
    if scope is not None:
        conditions.append(scope)
    return conditions


@router.get("/warranty-expiring")
async def get_warranty_expiring_assets(
    days: int = Query(30, ge=1, le=365, description="提前提醒天数"),
    db: AsyncSession = Depends(get_db),
    ctx: PermissionContext = Depends(get_permission_context),
):
    """获取即将过保的资产"""
    today = _today()
    threshold = today + timedelta(days=days)
    conditions = await _warranty_conditions(db, ctx, today, threshold)

    total = int(await db.scalar(select(func.count(Asset.id)).where(*conditions)) or 0)
    assets = (
        await db.execute(
            select(Asset)
            .where(*conditions)
            .order_by(Asset.warranty_expire_date, Asset.id)
            .limit(_MAX_REMINDER_ROWS)
        )
    ).scalars().all()

    items = []
    for asset in assets:
        expire_date = _as_date(asset.warranty_expire_date)
        items.append(
            {
                "id": asset.id,
                "name": asset.name,
                "assetCode": asset.asset_code,
                "warrantyExpireDate": expire_date.isoformat() if expire_date else None,
                "daysRemaining": (expire_date - today).days if expire_date else None,
                "status": asset.status.value if hasattr(asset.status, "value") else asset.status,
            }
        )
    return {"total": total, "items": items}


@router.get("/maintenance-due")
async def get_maintenance_due(
    days: int = Query(30, ge=1, le=365, description="提前提醒天数"),
    db: AsyncSession = Depends(get_db),
    ctx: PermissionContext = Depends(get_permission_context),
):
    """获取即将需要维保的资产"""
    today = _today()
    threshold = today + timedelta(days=days)
    conditions = await _maintenance_conditions(db, ctx, today, threshold)

    total = int(
        await db.scalar(
            select(func.count(AssetMaintenanceLog.id))
            .join(Asset, Asset.id == AssetMaintenanceLog.asset_id)
            .where(*conditions)
        )
        or 0
    )
    rows = (
        await db.execute(
            select(AssetMaintenanceLog, Asset)
            .join(Asset, Asset.id == AssetMaintenanceLog.asset_id)
            .where(*conditions)
            .order_by(AssetMaintenanceLog.next_maintenance_date, AssetMaintenanceLog.id)
            .limit(_MAX_REMINDER_ROWS)
        )
    ).all()

    items = []
    for log, asset in rows:
        next_date = _as_date(log.next_maintenance_date)
        last_date = _as_date(log.maintenance_date)
        items.append(
            {
                "id": asset.id,
                "name": asset.name,
                "assetCode": asset.asset_code,
                "maintenanceType": log.maintenance_type,
                "nextMaintenanceDate": next_date.isoformat() if next_date else None,
                "daysRemaining": (next_date - today).days if next_date else None,
                "lastMaintenanceDate": last_date.isoformat() if last_date else None,
                "lastMaintenanceVendor": log.vendor,
            }
        )
    return {"total": total, "items": items}


@router.get("/summary")
async def get_reminder_summary(
    db: AsyncSession = Depends(get_db),
    ctx: PermissionContext = Depends(get_permission_context),
):
    """获取提醒摘要（仪表盘用）"""
    today = _today()
    in_7_days = today + timedelta(days=7)
    in_30_days = today + timedelta(days=30)

    warranty_7 = await _warranty_conditions(db, ctx, today, in_7_days)
    warranty_30 = await _warranty_conditions(db, ctx, today, in_30_days)
    maintenance_30 = await _maintenance_conditions(db, ctx, today, in_30_days)

    expiring_7 = int(
        await db.scalar(select(func.count(Asset.id)).where(*warranty_7)) or 0
    )
    expiring_30 = int(
        await db.scalar(select(func.count(Asset.id)).where(*warranty_30)) or 0
    )
    maintenance_due = int(
        await db.scalar(
            select(func.count(AssetMaintenanceLog.id))
            .join(Asset, Asset.id == AssetMaintenanceLog.asset_id)
            .where(*maintenance_30)
        )
        or 0
    )

    return {
        "warrantyExpiring7Days": expiring_7,
        "warrantyExpiring30Days": expiring_30,
        "maintenanceDue30Days": maintenance_due,
    }
