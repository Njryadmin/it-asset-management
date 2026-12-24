"""Asset transfer (assign / transfer) endpoints.

Transfers are validated against the caller's asset scope, the referenced user
and department must exist, and every transfer writes an audit entry together
with the asset mutation in one transaction.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import get_current_active_user, get_permission_context
from app.core.database import get_db
from app.core.rbac import (
    PermissionContext,
    asset_scope_condition,
    ensure_asset_visible,
)
from app.models import Asset, AssetTransferLog, Department, User
from app.schemas.schemas import AssetTransferLogResponse, AssetTransferRequest
from app.services.audit_service import log_action

router = APIRouter(prefix="/asset-transfers", tags=["资产管理"])

_BIZ_TYPE = "asset_transfers"


class AssetTransferLogListResponse(BaseModel):
    total: int
    items: list[AssetTransferLogResponse]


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
        operator_id=log.operator_id,
        created_at=log.created_at,
        asset_name=asset_names.get(log.asset_id),
        from_user_name=users.get(log.from_user_id) if log.from_user_id else None,
        to_user_name=users.get(log.to_user_id) if log.to_user_id else None,
        from_department_name=depts.get(log.from_department_id) if log.from_department_id else None,
        to_department_name=depts.get(log.to_department_id) if log.to_department_id else None,
        operator_name=users.get(log.operator_id),
    )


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
    """创建资产转移/分配记录"""
    # Soft-deleted assets are excluded by the session filter, so this is a 404.
    asset = await _get_visible_asset(db, ctx, transfer.asset_id)

    if transfer.to_user_id is not None:
        target_user = await db.scalar(
            select(User.id).where(User.id == transfer.to_user_id, User.deleted_at.is_(None))
        )
        if target_user is None:
            raise HTTPException(status_code=404, detail="接收人不存在")
    if transfer.to_department_id is not None:
        target_dept = await db.scalar(
            select(Department.id).where(Department.id == transfer.to_department_id)
        )
        if target_dept is None:
            raise HTTPException(status_code=404, detail="目标部门不存在")
    if transfer.to_user_id is None and transfer.to_department_id is None:
        raise HTTPException(status_code=422, detail="必须指定接收用户或目标部门")

    from_user_id = asset.assigned_to
    from_department_id = asset.department_id

    log = AssetTransferLog(
        asset_id=asset.id,
        from_user_id=from_user_id,
        to_user_id=transfer.to_user_id,
        from_department_id=from_department_id,
        to_department_id=transfer.to_department_id,
        transfer_type="transfer" if transfer.to_user_id is not None else "assign",
        reason=transfer.reason,
        operator_id=current_user.id,
    )
    db.add(log)

    if transfer.to_user_id is not None:
        asset.assigned_to = transfer.to_user_id
    if transfer.to_department_id is not None:
        asset.department_id = transfer.to_department_id
    asset.updated_at = datetime.now(timezone.utc)
    await db.flush()

    await log_action(
        db,
        biz_type=_BIZ_TYPE,
        biz_id=log.id,
        action="TRANSFER",
        actor=current_user,
        before={"assigned_to": from_user_id, "department_id": from_department_id},
        after={
            "assigned_to": asset.assigned_to,
            "department_id": asset.department_id,
            "transfer_type": log.transfer_type,
            "reason": log.reason,
        },
        asset_code=asset.asset_code,
        summary=f"资产{'转移' if log.transfer_type == 'transfer' else '分配'}：{asset.name}",
    )
    await db.commit()
    await db.refresh(log)

    user_ids, dept_ids = _collect_ids([log])
    users, depts = await _names(db, user_ids, dept_ids)
    return _to_response(log, users, depts, {asset.id: asset.name})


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
