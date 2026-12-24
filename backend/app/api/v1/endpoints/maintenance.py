"""Asset maintenance log endpoints.

Every read and write is gated on the referenced asset being inside the caller's
data scope (404 otherwise), and every mutation leaves an audit entry.
"""
from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import get_current_active_user, get_permission_context
from app.core.database import get_db
from app.core.rbac import PermissionContext, asset_scope_condition, ensure_asset_visible
from app.models import Asset, AssetStatus, User
from app.models.maintenance_log import AssetMaintenanceLog
from app.services.asset_state import STATUS_LABELS, ensure_transition
from app.services.audit_service import log_action

router = APIRouter(prefix="/asset-maintenance-logs", tags=["维保记录"])

_BIZ_TYPE = "asset_maintenance"


# ============ Schemas ============
class MaintenanceLogCreate(BaseModel):
    asset_id: int
    maintenance_type: str = Field(..., max_length=50)
    maintenance_date: date
    vendor: Optional[str] = Field(default=None, max_length=200)
    cost: Optional[Decimal] = Field(default=None, ge=0, max_digits=12, decimal_places=2)
    description: Optional[str] = None
    next_maintenance_date: Optional[date] = None


class MaintenanceLogUpdate(BaseModel):
    maintenance_type: Optional[str] = Field(default=None, max_length=50)
    maintenance_date: Optional[date] = None
    vendor: Optional[str] = Field(default=None, max_length=200)
    cost: Optional[Decimal] = Field(default=None, ge=0, max_digits=12, decimal_places=2)
    description: Optional[str] = None
    next_maintenance_date: Optional[date] = None


class MaintenanceLogResponse(BaseModel):
    id: int
    asset_id: int
    asset_name: Optional[str] = None
    maintenance_type: str
    maintenance_date: date
    vendor: Optional[str]
    cost: Optional[float]
    description: Optional[str]
    next_maintenance_date: Optional[date]
    created_by: Optional[int]
    created_at: Optional[datetime] = None

    class Config:
        from_attributes = True


class MaintenanceLogListResponse(BaseModel):
    total: int
    items: List[MaintenanceLogResponse]


# ============ Helpers ============
def _log_snapshot(log: AssetMaintenanceLog) -> dict:
    """JSON-safe snapshot (Numeric cost is stored as a string, not a float)."""
    return {
        "asset_id": log.asset_id,
        "maintenance_type": log.maintenance_type,
        "maintenance_date": log.maintenance_date.isoformat() if log.maintenance_date else None,
        "vendor": log.vendor,
        "cost": str(log.cost) if log.cost is not None else None,
        "description": log.description,
        "next_maintenance_date": (
            log.next_maintenance_date.isoformat() if log.next_maintenance_date else None
        ),
    }


def _to_response(log: AssetMaintenanceLog, asset_name: str | None = None) -> MaintenanceLogResponse:
    return MaintenanceLogResponse(
        id=log.id,
        asset_id=log.asset_id,
        asset_name=asset_name,
        maintenance_type=log.maintenance_type,
        maintenance_date=log.maintenance_date,
        vendor=log.vendor,
        cost=float(log.cost) if log.cost is not None else None,
        description=log.description,
        next_maintenance_date=log.next_maintenance_date,
        created_by=log.created_by,
        created_at=log.created_at,
    )


async def _get_visible_asset(
    db: AsyncSession, ctx: PermissionContext, asset_id: int, *, allow_deleted: bool = False
) -> Asset:
    """Resolve the asset and enforce the caller's data scope (404 when hidden)."""
    stmt = select(Asset).where(Asset.id == asset_id)
    if allow_deleted:
        asset = (
            await db.execute(stmt, execution_options={"include_deleted": True})
        ).scalar_one_or_none()
    else:
        asset = await db.scalar(stmt)
    if asset is None:
        raise HTTPException(status_code=404, detail="资产不存在")
    await ensure_asset_visible(db, ctx, asset)
    return asset


# ============ Endpoints ============
@router.get("", response_model=MaintenanceLogListResponse)
async def list_maintenance_logs(
    asset_id: Optional[int] = Query(None, description="资产ID；不传则返回可见范围内的全部记录"),
    maintenance_type: Optional[str] = Query(None, max_length=50, description="维保类型"),
    start_date: Optional[date] = Query(None, description="维保日期起"),
    end_date: Optional[date] = Query(None, description="维保日期止"),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
    ctx: PermissionContext = Depends(get_permission_context),
):
    """获取维保记录列表（可按资产 / 类型 / 日期筛选，分页）"""
    if start_date is not None and end_date is not None and start_date > end_date:
        raise HTTPException(status_code=422, detail="开始日期不能晚于结束日期")

    conditions = [Asset.deleted_at.is_(None)]
    if asset_id is not None:
        # An explicit asset must be visible to the caller (404 otherwise).
        await _get_visible_asset(db, ctx, asset_id)
        conditions.append(AssetMaintenanceLog.asset_id == asset_id)
    else:
        scope = await asset_scope_condition(db, ctx)
        if scope is not None:
            conditions.append(scope)

    if maintenance_type:
        conditions.append(AssetMaintenanceLog.maintenance_type == maintenance_type)
    if start_date is not None:
        conditions.append(AssetMaintenanceLog.maintenance_date >= start_date)
    if end_date is not None:
        conditions.append(AssetMaintenanceLog.maintenance_date <= end_date)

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
            select(AssetMaintenanceLog, Asset.name)
            .join(Asset, Asset.id == AssetMaintenanceLog.asset_id)
            .where(*conditions)
            .order_by(AssetMaintenanceLog.maintenance_date.desc(), AssetMaintenanceLog.id.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    ).all()

    return {
        "total": total,
        "items": [_to_response(log, asset_name) for log, asset_name in rows],
    }


@router.post("", response_model=MaintenanceLogResponse)
async def create_maintenance_log(
    data: MaintenanceLogCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
    ctx: PermissionContext = Depends(get_permission_context),
):
    """创建维保记录"""
    asset = await _get_visible_asset(db, ctx, data.asset_id)

    log = AssetMaintenanceLog(**data.model_dump(), created_by=current_user.id)
    db.add(log)
    await db.flush()

    # 维保开始：闲置/使用中的资产自动转入维护中（其余状态保持不变，不阻断维保登记）。
    if asset.status in (AssetStatus.IDLE, AssetStatus.IN_USE):
        previous_status = asset.status
        ensure_transition(previous_status, AssetStatus.MAINTENANCE)
        asset.status = AssetStatus.MAINTENANCE
        await log_action(
            db,
            biz_type="assets",
            biz_id=asset.id,
            action="STATUS_CHANGE",
            actor=current_user,
            before={"status": previous_status.value},
            after={
                "status": AssetStatus.MAINTENANCE.value,
                "reason": "登记维保记录自动转入维护中",
                "maintenance_log_id": log.id,
            },
            asset_code=asset.asset_code,
            summary=f"资产转入维护中：{asset.name}",
        )

    await log_action(
        db,
        biz_type=_BIZ_TYPE,
        biz_id=log.id,
        action="CREATE",
        actor=current_user,
        before=None,
        after=_log_snapshot(log),
        asset_code=asset.asset_code,
        summary=f"新增维保记录：{asset.name}（{log.maintenance_type}）",
    )
    await db.commit()
    await db.refresh(log)
    return _to_response(log, asset.name)


@router.put("/{log_id}", response_model=MaintenanceLogResponse)
async def update_maintenance_log(
    log_id: int,
    data: MaintenanceLogUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
    ctx: PermissionContext = Depends(get_permission_context),
):
    """更新维保记录"""
    log = await db.scalar(select(AssetMaintenanceLog).where(AssetMaintenanceLog.id == log_id))
    if log is None:
        raise HTTPException(status_code=404, detail="维保记录不存在")

    # The asset may already be soft-deleted: the history row still has to be
    # editable, but only for callers whose scope covers it.
    asset = await _get_visible_asset(db, ctx, log.asset_id, allow_deleted=True)

    before = _log_snapshot(log)
    for key, value in data.model_dump(exclude_unset=True).items():
        setattr(log, key, value)
    await db.flush()

    await log_action(
        db,
        biz_type=_BIZ_TYPE,
        biz_id=log.id,
        action="UPDATE",
        actor=current_user,
        before=before,
        after=_log_snapshot(log),
        asset_code=asset.asset_code,
        summary=f"修改维保记录：{asset.name}（{log.maintenance_type}）",
    )
    await db.commit()
    await db.refresh(log)
    return _to_response(log, asset.name)


@router.delete("/{log_id}")
async def delete_maintenance_log(
    log_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
    ctx: PermissionContext = Depends(get_permission_context),
):
    """删除维保记录（维保记录不被其它表引用，可以安全删除）"""
    log = await db.scalar(select(AssetMaintenanceLog).where(AssetMaintenanceLog.id == log_id))
    if log is None:
        raise HTTPException(status_code=404, detail="维保记录不存在")

    asset = await _get_visible_asset(db, ctx, log.asset_id, allow_deleted=True)

    before = _log_snapshot(log)
    await db.delete(log)

    # 该资产已没有任何维保记录：从维护中恢复为使用中（有使用人）或闲置（无使用人）。
    remaining = int(
        await db.scalar(
            select(func.count(AssetMaintenanceLog.id)).where(
                AssetMaintenanceLog.asset_id == log.asset_id,
                AssetMaintenanceLog.id != log_id,
            )
        )
        or 0
    )
    restore_to: AssetStatus | None = None
    if asset.deleted_at is None and remaining == 0 and asset.status == AssetStatus.MAINTENANCE:
        restore_to = AssetStatus.IN_USE if asset.assigned_to is not None else AssetStatus.IDLE
        ensure_transition(asset.status, restore_to)
        asset.status = restore_to

    await log_action(
        db,
        biz_type=_BIZ_TYPE,
        biz_id=log_id,
        action="DELETE",
        actor=current_user,
        before=before,
        after=None,
        asset_code=asset.asset_code,
        summary=f"删除维保记录：{asset.name}（{before.get('maintenance_type')}）",
    )
    if restore_to is not None:
        await log_action(
            db,
            biz_type="assets",
            biz_id=asset.id,
            action="STATUS_CHANGE",
            actor=current_user,
            before={"status": AssetStatus.MAINTENANCE.value},
            after={
                "status": restore_to.value,
                "reason": "维保记录已全部删除，自动恢复状态",
                "had_assignee": asset.assigned_to is not None,
            },
            asset_code=asset.asset_code,
            summary=f"维保结束，资产状态自动恢复为{STATUS_LABELS[restore_to]}：{asset.name}",
        )
    await db.commit()
    return {"message": "删除成功"}
