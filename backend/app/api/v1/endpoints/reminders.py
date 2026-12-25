"""Reminder endpoints (warranty expiry / maintenance due).

`assets.warranty_expire_date` and `next_maintenance_date` are `DATE` columns and
`today` is a plain `date`, so the comparisons and `(expire - today).days` never
mix a tz-aware datetime with a date. All three endpoints share the same
filters (soft-deleted assets excluded, only in_use/idle assets, caller's data
scope) so the summary always agrees with the two lists.

`GET /reminders/center` (v3.1) bundles every reminder group into one response
for the reminder centre page. It is authenticated-only, so a group whose
permission is missing (or whose table a parallel module has not created yet)
comes back empty instead of failing the whole page.
"""
from __future__ import annotations

import logging
from datetime import date, datetime, timedelta, timezone

from fastapi import APIRouter, Depends, Query
from sqlalchemy import false, func, select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import get_permission_context
from app.core.database import get_db
from app.core.rbac import PermissionContext, asset_scope_condition, department_scope_ids
from app.models import (
    Asset,
    AssetDisposal,
    AssetMaintenanceLog,
    AssetStatus,
    AssetTransferLog,
    Department,
    PurchaseRequest,
    Stocktake,
    StocktakeItem,
    User,
)
from app.models.approval_instance import ApprovalInstance

logger = logging.getLogger(__name__)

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


# =========================================================================== #
# Reminder centre (v3.1)
# =========================================================================== #
_CENTER_GROUP_LIMIT = 20
_IDLE_DAYS = 90


def _status_text(value) -> str | None:
    return value.value if hasattr(value, "value") else value


def _iso(value: date | datetime | None) -> str | None:
    """ISO text for DATE ("2026-12-24") and TIMESTAMPTZ ("...T09:00:00+00:00")."""
    if value is None:
        return None
    return value.isoformat()


async def _table_exists(db: AsyncSession, table_name: str) -> bool:
    """Guard for tables owned by parallel modules (PostgreSQL ``to_regclass``)."""
    try:
        found = await db.scalar(
            text("SELECT to_regclass(:qualified)"), {"qualified": f"public.{table_name}"}
        )
    except Exception as exc:  # pragma: no cover - depends on the database
        logger.debug("检查表 %s 是否存在失败：%s", table_name, exc)
        return False
    return found is not None


async def _center_warranty(db: AsyncSession, ctx: PermissionContext, today: date):
    """Returns (30 天内数量, 7 天内数量, 前 N 条明细)."""
    cond_30 = await _warranty_conditions(db, ctx, today, today + timedelta(days=30))
    cond_7 = await _warranty_conditions(db, ctx, today, today + timedelta(days=7))
    total_30 = int(await db.scalar(select(func.count(Asset.id)).where(*cond_30)) or 0)
    total_7 = int(await db.scalar(select(func.count(Asset.id)).where(*cond_7)) or 0)
    assets = (
        await db.execute(
            select(Asset)
            .where(*cond_30)
            .order_by(Asset.warranty_expire_date, Asset.id)
            .limit(_CENTER_GROUP_LIMIT)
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
                "status": _status_text(asset.status),
            }
        )
    return total_30, total_7, items


async def _center_maintenance(db: AsyncSession, ctx: PermissionContext, today: date):
    """Returns (30 天内数量, 前 N 条明细)."""
    conditions = await _maintenance_conditions(db, ctx, today, today + timedelta(days=30))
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
            .limit(_CENTER_GROUP_LIMIT)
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
    return total, items


async def _center_approvals(db: AsyncSession, ctx: PermissionContext):
    """Returns (待审批总数, 前 N 条明细). Scoped callers see their own requests."""
    conditions = [ApprovalInstance.status == "pending"]
    if not ctx.unrestricted:
        conditions.append(ApprovalInstance.applicant_id == ctx.user_id)
    total = int(
        await db.scalar(select(func.count(ApprovalInstance.id)).where(*conditions)) or 0
    )
    rows = (
        await db.execute(
            select(ApprovalInstance)
            .where(*conditions)
            .order_by(ApprovalInstance.created_at.desc(), ApprovalInstance.id.desc())
            .limit(_CENTER_GROUP_LIMIT)
        )
    ).scalars().all()

    pr_ids = {
        int(item.biz_id)
        for item in rows
        if item.biz_type == "purchase_request" and item.biz_id
    }
    titles: dict[int, str] = {}
    if pr_ids:
        titles = {
            int(pid): title
            for pid, title in (
                await db.execute(
                    select(PurchaseRequest.id, PurchaseRequest.title).where(
                        PurchaseRequest.id.in_(pr_ids)
                    )
                )
            ).all()
        }

    items = [
        {
            "id": item.id,
            "instanceNo": item.instance_no,
            "bizType": item.biz_type,
            "bizId": item.biz_id,
            "bizTitle": titles.get(int(item.biz_id)) if item.biz_id else None,
            "applicantName": item.applicant_name,
            "currentStep": item.current_step,
            "totalSteps": item.total_steps,
            "status": item.status,
            "createdAt": _iso(item.created_at),
        }
        for item in rows
    ]
    return total, items


async def _center_disposals(db: AsyncSession, ctx: PermissionContext):
    """Returns (待审报废总数, 前 N 条明细); empty while the table is missing."""
    if not await _table_exists(db, "asset_disposals"):
        return 0, []
    conditions = [AssetDisposal.status == "pending"]
    scope = await asset_scope_condition(db, ctx)
    if scope is not None:
        conditions.append(scope)
    total = int(
        await db.scalar(
            select(func.count(AssetDisposal.id))
            .join(Asset, Asset.id == AssetDisposal.asset_id)
            .where(*conditions)
        )
        or 0
    )
    rows = (
        await db.execute(
            select(AssetDisposal, Asset.asset_code, Asset.name)
            .join(Asset, Asset.id == AssetDisposal.asset_id)
            .where(*conditions)
            .order_by(AssetDisposal.created_at, AssetDisposal.id)
            .limit(_CENTER_GROUP_LIMIT)
        )
    ).all()

    requester_ids = {
        disposal.requested_by for disposal, _code, _name in rows if disposal.requested_by
    }
    requester_names: dict[int, str] = {}
    if requester_ids:
        name_rows = await db.execute(
            select(User.id, User.full_name, User.username).where(User.id.in_(requester_ids))
        )
        requester_names = {row.id: (row.full_name or row.username) for row in name_rows.all()}

    items = [
        {
            "id": disposal.id,
            "assetId": disposal.asset_id,
            "assetCode": asset_code,
            "assetName": asset_name,
            "status": disposal.status,
            "reason": disposal.reason,
            "requestedBy": disposal.requested_by,
            "requestedByName": requester_names.get(disposal.requested_by),
            "createdAt": _iso(disposal.created_at),
        }
        for disposal, asset_code, asset_name in rows
    ]
    return total, items


async def _stocktake_scope_conditions(
    db: AsyncSession, ctx: PermissionContext
) -> list:
    """Scoped callers only see stocktakes bound to a department in their scope."""
    if ctx.unrestricted:
        return []
    ids = await department_scope_ids(db, ctx.department_ids)
    if not ids:
        return [false()]
    return [Stocktake.scope_type == "department", Stocktake.scope_id.in_(ids)]


async def _center_stocktakes(db: AsyncSession, ctx: PermissionContext):
    """Returns (差异明细总数, 有差异的盘点单数, 前 N 条明细)."""
    if not await _table_exists(db, "stocktakes"):
        return 0, 0, []
    scope = await _stocktake_scope_conditions(db, ctx)
    diff_filter = StocktakeItem.result.in_(("missing", "moved"))
    missing_expr = func.count(StocktakeItem.id).filter(StocktakeItem.result == "missing")
    moved_expr = func.count(StocktakeItem.id).filter(StocktakeItem.result == "moved")

    rows = (
        await db.execute(
            select(
                Stocktake,
                func.count(StocktakeItem.id),
                missing_expr,
                moved_expr,
            )
            .join(StocktakeItem, StocktakeItem.stocktake_id == Stocktake.id)
            .where(Stocktake.status != "cancelled", *scope)
            .group_by(Stocktake.id)
            .having(func.count(StocktakeItem.id).filter(diff_filter) >= 1)
            .order_by(Stocktake.created_at.desc(), Stocktake.id.desc())
        )
    ).all()

    diff_total = sum(int(missing or 0) + int(moved or 0) for _, _, missing, moved in rows)
    items = [
        {
            "stocktakeId": stocktake.id,
            "code": stocktake.code,
            "name": stocktake.name,
            "status": stocktake.status,
            "totalCount": int(total or 0),
            "diffCount": int(missing or 0) + int(moved or 0),
            "missingCount": int(missing or 0),
            "movedCount": int(moved or 0),
        }
        for stocktake, total, missing, moved in rows[:_CENTER_GROUP_LIMIT]
    ]
    return diff_total, len(rows), items


async def _center_overdue_returns(db: AsyncSession, ctx: PermissionContext, today: date):
    """Returns (逾期未归还总数, 前 N 条明细)."""
    conditions = [
        AssetTransferLog.expected_return_date.isnot(None),
        AssetTransferLog.expected_return_date < today,
        AssetTransferLog.returned_at.is_(None),
    ]
    scope = await asset_scope_condition(db, ctx)
    if scope is not None:
        conditions.append(scope)
    total = int(
        await db.scalar(
            select(func.count(AssetTransferLog.id))
            .join(Asset, Asset.id == AssetTransferLog.asset_id)
            .where(*conditions)
        )
        or 0
    )
    rows = (
        await db.execute(
            select(
                AssetTransferLog,
                Asset.asset_code,
                Asset.name,
                User.full_name,
                User.username,
            )
            .join(Asset, Asset.id == AssetTransferLog.asset_id)
            .outerjoin(User, User.id == AssetTransferLog.to_user_id)
            .where(*conditions)
            .order_by(AssetTransferLog.expected_return_date, AssetTransferLog.id)
            .limit(_CENTER_GROUP_LIMIT)
        )
    ).all()

    items = []
    for log, asset_code, asset_name, full_name, username in rows:
        expected = _as_date(log.expected_return_date)
        items.append(
            {
                "id": log.id,
                "assetId": log.asset_id,
                "assetCode": asset_code,
                "assetName": asset_name,
                "borrowerName": (full_name or "").strip() or (username or "").strip() or None,
                "expectedReturnDate": expected.isoformat() if expected else None,
                "overdueDays": (today - expected).days if expected else None,
                "transferType": log.transfer_type,
            }
        )
    return total, items


async def _center_idle(db: AsyncSession, ctx: PermissionContext, now: datetime):
    """Returns (闲置超 90 天总数, 前 N 条明细).

    "Idle since" is approximated by the most recent of assigned_at / updated_at /
    created_at, which is the only activity stamp the asset row carries.
    """
    reference = func.coalesce(Asset.assigned_at, Asset.updated_at, Asset.created_at)
    conditions = [
        Asset.status == AssetStatus.IDLE,
        reference <= now - timedelta(days=_IDLE_DAYS),
    ]
    scope = await asset_scope_condition(db, ctx)
    if scope is not None:
        conditions.append(scope)
    total = int(await db.scalar(select(func.count(Asset.id)).where(*conditions)) or 0)
    rows = (
        await db.execute(
            select(Asset, Department.name, reference.label("last_activity"))
            .outerjoin(Department, Department.id == Asset.department_id)
            .where(*conditions)
            .order_by(reference, Asset.id)
            .limit(_CENTER_GROUP_LIMIT)
        )
    ).all()

    items = []
    for asset, department_name, last_activity in rows:
        idle_days = None
        last_iso = None
        if isinstance(last_activity, datetime):
            last_dt = (
                last_activity
                if last_activity.tzinfo is not None
                else last_activity.replace(tzinfo=timezone.utc)
            )
            idle_days = max((now - last_dt).days, 0)
            last_iso = last_dt.isoformat()
        elif isinstance(last_activity, date):
            idle_days = max((now.date() - last_activity).days, 0)
            last_iso = last_activity.isoformat()
        items.append(
            {
                "id": asset.id,
                "assetCode": asset.asset_code,
                "name": asset.name,
                "status": _status_text(asset.status),
                "idleDays": idle_days,
                "lastActivityAt": last_iso,
                "departmentName": department_name,
            }
        )
    return total, items


@router.get("/center")
async def get_reminder_center(
    db: AsyncSession = Depends(get_db),
    ctx: PermissionContext = Depends(get_permission_context),
):
    """提醒中心：一次返回各类提醒的数量与明细

    任一时刻都返回全部 7 个分组（``type`` 值标识），无权限或表尚未创建的分组
    为空数组，不会返回 403；每组最多 20 条，``truncated`` 标记是否被截断。
    """
    today = _today()
    now = datetime.now(timezone.utc)

    async def _safe(label: str, factory, fallback):
        """Run one group query in a savepoint; a failure yields the fallback."""
        try:
            async with db.begin_nested():
                return await factory()
        except SQLAlchemyError as exc:
            logger.warning("提醒中心 %s 查询失败：%s", label, exc)
            return fallback

    warranty7 = warranty30 = 0
    warranty_items: list = []
    if ctx.has("maintenance:read"):
        warranty30, warranty7, warranty_items = await _safe(
            "warranty", lambda: _center_warranty(db, ctx, today), (0, 0, [])
        )

    maintenance_total = 0
    maintenance_items: list = []
    if ctx.has("maintenance:read"):
        maintenance_total, maintenance_items = await _safe(
            "maintenance", lambda: _center_maintenance(db, ctx, today), (0, [])
        )

    approvals_total = 0
    approvals_items: list = []
    if ctx.has("approvals:read"):
        approvals_total, approvals_items = await _safe(
            "approvals", lambda: _center_approvals(db, ctx), (0, [])
        )

    disposals_total = 0
    disposals_items: list = []
    if ctx.has("disposals:read"):
        disposals_total, disposals_items = await _safe(
            "disposals", lambda: _center_disposals(db, ctx), (0, [])
        )

    stocktake_diff_total = stocktake_total = 0
    stocktake_items: list = []
    if ctx.has("stocktakes:read"):
        stocktake_diff_total, stocktake_total, stocktake_items = await _safe(
            "stocktakes", lambda: _center_stocktakes(db, ctx), (0, 0, [])
        )

    overdue_total = 0
    overdue_items: list = []
    if ctx.has("transfers:read"):
        overdue_total, overdue_items = await _safe(
            "overdueReturns", lambda: _center_overdue_returns(db, ctx, today), (0, [])
        )

    idle_total = 0
    idle_items: list = []
    if ctx.has("assets:read"):
        idle_total, idle_items = await _safe(
            "idle", lambda: _center_idle(db, ctx, now), (0, [])
        )

    def _group(type_name: str, items: list, total: int) -> dict:
        return {
            "type": type_name,
            "items": items,
            "total": total,
            "truncated": total > len(items),
        }

    return {
        "summary": {
            "warranty7": warranty7,
            "warranty30": warranty30,
            "maintenance30": maintenance_total,
            "approvalsPending": approvals_total,
            "disposalsPending": disposals_total,
            "stocktakeDiffs": stocktake_diff_total,
            "overdueReturns": overdue_total,
            "idleOver90": idle_total,
        },
        "groups": [
            _group("warranty", warranty_items, warranty30),
            _group("maintenance", maintenance_items, maintenance_total),
            _group("approvals", approvals_items, approvals_total),
            _group("disposals", disposals_items, disposals_total),
            _group("stocktakes", stocktake_items, stocktake_total),
            _group("overdueReturns", overdue_items, overdue_total),
            _group("idle", idle_items, idle_total),
        ],
    }
