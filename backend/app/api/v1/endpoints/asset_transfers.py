"""Asset transfer (assign / transfer) endpoints.

Transfers are validated against the caller's asset scope, the referenced user
and department must exist, and every transfer writes an audit entry together
with the asset mutation in one transaction.
"""
from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import get_current_active_user, get_permission_context
from app.core.database import get_db
from app.core.rbac import (
    PermissionContext,
    asset_scope_condition,
    ensure_asset_visible,
)
from app.models import Asset, AssetStatus, AssetTransferLog, Department, User
from app.schemas.schemas import AssetTransferLogResponse, AssetTransferRequest
from app.services.asset_state import ensure_transition
from app.services.audit_service import log_action

router = APIRouter(prefix="/asset-transfers", tags=["资产管理"])

_BIZ_TYPE = "asset_transfers"
_TYPE_LABELS = {"assign": "领用", "transfer": "调拨", "revoke": "归还"}


class AssetTransferLogListResponse(BaseModel):
    total: int
    items: list[AssetTransferLogResponse]


class OverdueTransferItem(BaseModel):
    id: int
    assetId: int
    assetCode: str
    assetName: str
    userId: int | None = None
    userName: str | None = None
    expectedReturnDate: date
    daysOverdue: int


class OverdueTransferListResponse(BaseModel):
    total: int
    items: list[OverdueTransferItem]


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #
async def _get_visible_asset(
    db: AsyncSession, ctx: PermissionContext, asset_id: int
) -> Asset:
    asset = await db.scalar(select(Asset).where(Asset.id == asset_id))
    if asset is None:
        raise HTTPException(status_code=404, detail="资产不存在")
    await ensure_asset_visible(db, ctx, asset)
    return asset


async def _names(
    db: AsyncSession, user_ids: set[int], dept_ids: set[int]
) -> tuple[dict[int, str], dict[int, str]]:
    users: dict[int, str] = {}
    if user_ids:
        rows = await db.execute(
            select(User.id, User.full_name, User.username).where(User.id.in_(user_ids))
        )
        users = {row.id: (row.full_name or row.username) for row in rows.all()}
    depts: dict[int, str] = {}
    if dept_ids:
        rows = await db.execute(
            select(Department.id, Department.name).where(Department.id.in_(dept_ids))
        )
        depts = {row.id: row.name for row in rows.all()}
    return users, depts


def _collect_ids(logs: list[AssetTransferLog]) -> tuple[set[int], set[int]]:
    user_ids: set[int] = set()
    dept_ids: set[int] = set()
    for log in logs:
        if log.from_user_id:
            user_ids.add(log.from_user_id)
        if log.to_user_id:
            user_ids.add(log.to_user_id)
        if log.operator_id:
            user_ids.add(log.operator_id)
        if log.from_department_id:
            dept_ids.add(log.from_department_id)
        if log.to_department_id:
            dept_ids.add(log.to_department_id)
    return user_ids, dept_ids


def _to_response(
    log: AssetTransferLog,
    users: dict[int, str],
    depts: dict[int, str],
    asset_names: dict[int, str],
) -> AssetTransferLogResponse:
    return AssetTransferLogResponse(
        id=log.id,
        asset_id=log.asset_id,
        from_user_id=log.from_user_id,
        to_user_id=log.to_user_id,
        from_department_id=log.from_department_id,
        to_department_id=log.to_department_id,
        transfer_type=log.transfer_type,
        reason=log.reason,
        expected_return_date=log.expected_return_date,
        returned_at=log.returned_at,
        operator_id=log.operator_id,
        created_at=log.created_at,
        asset_name=asset_names.get(log.asset_id),
        from_user_name=users.get(log.from_user_id) if log.from_user_id else None,
        to_user_name=users.get(log.to_user_id) if log.to_user_id else None,
        from_department_name=depts.get(log.from_department_id) if log.from_department_id else None,
        to_department_name=depts.get(log.to_department_id) if log.to_department_id else None,
        operator_name=users.get(log.operator_id),
    )


def resolve_transfer_type(transfer_type: str | None) -> str:
    """Legacy callers omit the type: keep their meaning — a plain transfer."""
    return transfer_type or "transfer"


def apply_transfer_to_asset(
    asset: Asset,
    *,
    transfer_type: str,
    to_user_id: int | None,
    to_department_id: int | None,
    now: datetime,
) -> None:
    """Apply one transfer to the asset in place.

    - assign (领用): -> in_use, `assigned_at = now`
    - transfer (调拨): reassign user/department, status unchanged
    - revoke (归还/收回): clear `assigned_to` and go back to idle

    Every status change goes through `ensure_transition`, so an illegal change
    (e.g. revoking a scrapped asset) raises 400.
    """
    if transfer_type == "revoke":
        ensure_transition(asset.status, AssetStatus.IDLE)
        asset.assigned_to = None
        asset.status = AssetStatus.IDLE
    elif transfer_type == "assign":
        ensure_transition(asset.status, AssetStatus.IN_USE)
        asset.assigned_to = to_user_id
        if to_department_id is not None:
            asset.department_id = to_department_id
        asset.status = AssetStatus.IN_USE
        asset.assigned_at = now
    elif transfer_type == "transfer":
        if to_user_id is not None:
            asset.assigned_to = to_user_id
        if to_department_id is not None:
            asset.department_id = to_department_id
    else:
        raise HTTPException(status_code=422, detail=f"无效的转移类型：{transfer_type}")
    asset.updated_at = now


def overdue_days(expected_return_date: date, today: date) -> int:
    """Days past the expected return date (0 when not yet due)."""
    return max((today - expected_return_date).days, 0)


# --------------------------------------------------------------------------- #
# Endpoints
# --------------------------------------------------------------------------- #
@router.post("", response_model=AssetTransferLogResponse)
async def create_transfer_log(
    transfer: AssetTransferRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
    ctx: PermissionContext = Depends(get_permission_context),
):
    """创建资产领用 / 调拨 / 归还记录，并在同一事务内更新资产状态。"""
    # Soft-deleted assets are excluded by the session filter, so this is a 404.
    asset = await _get_visible_asset(db, ctx, transfer.asset_id)
    transfer_type = resolve_transfer_type(transfer.transfer_type)
    now = datetime.now(timezone.utc)

    if transfer_type == "revoke":
        to_user_id = None
        to_department_id = None
    else:
        to_user_id = transfer.to_user_id
        to_department_id = transfer.to_department_id
        if transfer_type == "assign" and to_user_id is None:
            raise HTTPException(status_code=422, detail="领用必须指定使用人")
        if to_user_id is None and to_department_id is None:
            raise HTTPException(status_code=422, detail="必须指定接收用户或目标部门")
        if to_user_id is not None:
            target_user = await db.scalar(
                select(User.id).where(User.id == to_user_id, User.deleted_at.is_(None))
            )
            if target_user is None:
                raise HTTPException(status_code=404, detail="接收人不存在")
        if to_department_id is not None:
            target_dept = await db.scalar(
                select(Department.id).where(Department.id == to_department_id)
            )
            if target_dept is None:
                raise HTTPException(status_code=404, detail="目标部门不存在")

    from_user_id = asset.assigned_to
    from_department_id = asset.department_id
    before_status = asset.status

    # Raises 400 before anything is written when the status change is illegal.
    apply_transfer_to_asset(
        asset,
        transfer_type=transfer_type,
        to_user_id=to_user_id,
        to_department_id=to_department_id,
        now=now,
    )

    log = AssetTransferLog(
        asset_id=asset.id,
        from_user_id=from_user_id,
        to_user_id=to_user_id,
        from_department_id=from_department_id,
        to_department_id=to_department_id,
        transfer_type=transfer_type,
        reason=transfer.reason,
        expected_return_date=(
            transfer.expected_return_date if transfer_type == "assign" else None
        ),
        returned_at=now if transfer_type == "revoke" else None,
        operator_id=current_user.id,
    )
    db.add(log)

    if transfer_type == "revoke":
        # Close every still-open 领用 record so the asset leaves the overdue list.
        await db.execute(
            update(AssetTransferLog)
            .where(
                AssetTransferLog.asset_id == asset.id,
                AssetTransferLog.transfer_type == "assign",
                AssetTransferLog.returned_at.is_(None),
            )
            .values(returned_at=now)
        )
    await db.flush()

    await log_action(
        db,
        biz_type=_BIZ_TYPE,
        biz_id=log.id,
        action="TRANSFER",
        actor=current_user,
        before={
            "assigned_to": from_user_id,
            "department_id": from_department_id,
            "status": before_status.value,
        },
        after={
            "assigned_to": asset.assigned_to,
            "department_id": asset.department_id,
            "status": asset.status.value,
            "transfer_type": transfer_type,
            "reason": log.reason,
            "expected_return_date": (
                log.expected_return_date.isoformat() if log.expected_return_date else None
            ),
            "returned_at": log.returned_at.isoformat() if log.returned_at else None,
        },
        asset_code=asset.asset_code,
        summary=f"资产{_TYPE_LABELS[transfer_type]}：{asset.name}",
    )
    await db.commit()
    await db.refresh(log)

    user_ids, dept_ids = _collect_ids([log])
    users, depts = await _names(db, user_ids, dept_ids)
    return _to_response(log, users, depts, {asset.id: asset.name})


@router.get("/overdue", response_model=OverdueTransferListResponse)
async def list_overdue_transfers(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
    ctx: PermissionContext = Depends(get_permission_context),
):
    """已过预计归还日、尚未归还的领用记录（按资产数据范围过滤）。"""
    today = datetime.now(timezone.utc).date()
    conditions = [
        AssetTransferLog.transfer_type == "assign",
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
            select(AssetTransferLog, Asset)
            .join(Asset, Asset.id == AssetTransferLog.asset_id)
            .where(*conditions)
            .order_by(AssetTransferLog.expected_return_date, AssetTransferLog.id)
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    ).all()

    user_ids = {log.to_user_id for log, _asset in rows if log.to_user_id}
    users, _depts = await _names(db, user_ids, set())
    items = [
        OverdueTransferItem(
            id=log.id,
            assetId=asset.id,
            assetCode=asset.asset_code,
            assetName=asset.name,
            userId=log.to_user_id,
            userName=users.get(log.to_user_id) if log.to_user_id else None,
            expectedReturnDate=log.expected_return_date,
            daysOverdue=overdue_days(log.expected_return_date, today),
        )
        for log, asset in rows
        if log.expected_return_date is not None
    ]
    return OverdueTransferListResponse(total=total, items=items)


@router.get("/asset/{asset_id}", response_model=list[AssetTransferLogResponse])
async def get_asset_transfer_history(
    asset_id: int,
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
    ctx: PermissionContext = Depends(get_permission_context),
):
    """获取资产的转移历史"""
    asset = await _get_visible_asset(db, ctx, asset_id)

    logs = (
        await db.execute(
            select(AssetTransferLog)
            .where(AssetTransferLog.asset_id == asset_id)
            .order_by(AssetTransferLog.created_at.desc(), AssetTransferLog.id.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    ).scalars().all()

    user_ids, dept_ids = _collect_ids(list(logs))
    users, depts = await _names(db, user_ids, dept_ids)
    asset_names = {asset.id: asset.name}
    return [_to_response(log, users, depts, asset_names) for log in logs]


@router.get("", response_model=AssetTransferLogListResponse)
async def list_transfer_logs(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    keyword: Optional[str] = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
    ctx: PermissionContext = Depends(get_permission_context),
):
    """获取转移记录列表"""
    conditions = [Asset.deleted_at.is_(None)]
    scope = await asset_scope_condition(db, ctx)
    if scope is not None:
        conditions.append(scope)
    if keyword:
        conditions.append(AssetTransferLog.reason.ilike(f"%{keyword}%"))

    total = int(
        await db.scalar(
            select(func.count(AssetTransferLog.id))
            .join(Asset, Asset.id == AssetTransferLog.asset_id)
            .where(*conditions)
        )
        or 0
    )

    stmt = (
        select(AssetTransferLog)
        .join(Asset, Asset.id == AssetTransferLog.asset_id)
        .where(*conditions)
        .order_by(AssetTransferLog.created_at.desc(), AssetTransferLog.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    logs = (await db.execute(stmt)).scalars().all()

    user_ids, dept_ids = _collect_ids(list(logs))
    users, depts = await _names(db, user_ids, dept_ids)

    asset_ids = {log.asset_id for log in logs}
    asset_names: dict[int, str] = {}
    if asset_ids:
        rows = await db.execute(select(Asset.id, Asset.name).where(Asset.id.in_(asset_ids)))
        asset_names = {row.id: row.name for row in rows.all()}

    return {
        "total": total,
        "items": [_to_response(log, users, depts, asset_names) for log in logs],
    }
