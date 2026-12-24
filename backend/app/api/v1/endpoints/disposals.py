"""Asset disposal (retirement) endpoints.

    pending -> approved -> completed
    pending -> rejected

Only `complete` turns an asset into `scrapped`. Every read and write is gated on
the referenced asset being inside the caller's data scope (404 otherwise), and a
requester may never approve their own request.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import get_current_active_user, get_permission_context
from app.core.database import get_db
from app.core.rbac import PermissionContext, asset_scope_condition, ensure_asset_visible
from app.models.lifecycle import AssetDisposal
from app.models.models import Asset, User
from app.schemas.lifecycle import (
    DisposalApproveRequest,
    DisposalCompleteRequest,
    DisposalCreate,
    DisposalListResponse,
    DisposalRejectRequest,
    DisposalResponse,
)
from app.services import disposal_service

router = APIRouter(prefix="/disposals", tags=["报废处置"])


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #
def _label(user: User) -> str | None:
    return user.full_name or user.username


async def _get_visible_asset(db: AsyncSession, ctx: PermissionContext, asset_id: int) -> Asset:
    asset = await db.scalar(select(Asset).where(Asset.id == asset_id))
    if asset is None:
        raise HTTPException(status_code=404, detail="资产不存在")
    await ensure_asset_visible(db, ctx, asset)
    return asset


async def _get_visible_disposal(
    db: AsyncSession, ctx: PermissionContext, disposal_id: int
) -> tuple[AssetDisposal, Asset]:
    disposal = await db.scalar(select(AssetDisposal).where(AssetDisposal.id == disposal_id))
    if disposal is None:
        raise HTTPException(status_code=404, detail="报废处置单不存在")
    asset = await db.scalar(select(Asset).where(Asset.id == disposal.asset_id))
    if asset is None:
        # Soft-deleted asset: the disposal record is not reachable either.
        raise HTTPException(status_code=404, detail="报废处置单不存在")
    await ensure_asset_visible(db, ctx, asset)
    return disposal, asset


async def _user_names(db: AsyncSession, user_ids: set[int]) -> dict[int, str]:
    ids = {i for i in user_ids if i is not None}
    if not ids:
        return {}
    rows = await db.execute(
        select(User.id, User.full_name, User.username).where(User.id.in_(ids))
    )
    return {row.id: (row.full_name or row.username) for row in rows.all()}


def _present(
    disposal: AssetDisposal,
    *,
    asset_name: str | None,
    asset_code: str | None,
    requester_name: str | None,
    approver_name: str | None,
) -> DisposalResponse:
    return DisposalResponse(
        id=disposal.id,
        asset_id=disposal.asset_id,
        asset_name=asset_name,
        asset_code=asset_code,
        status=disposal.status,
        reason=disposal.reason,
        method=disposal.method,
        residual_value=disposal.residual_value,
        requested_by=disposal.requested_by,
        requester_name=requester_name,
        approved_by=disposal.approved_by,
        approver_name=approver_name,
        approved_at=disposal.approved_at,
        approver_comment=disposal.approver_comment,
        disposed_at=disposal.disposed_at,
        note=disposal.note,
        created_at=disposal.created_at,
        updated_at=disposal.updated_at,
    )


# --------------------------------------------------------------------------- #
# Endpoints
# --------------------------------------------------------------------------- #
@router.post("", response_model=DisposalResponse, status_code=201)
async def create_disposal(
    payload: DisposalCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
    ctx: PermissionContext = Depends(get_permission_context),
):
    """发起报废处置申请（资产须存在、未软删、未报废且无未完成处置单）"""
    asset = await _get_visible_asset(db, ctx, payload.asset_id)
    disposal = await disposal_service.create_disposal(
        db, asset=asset, payload=payload, actor=current_user
    )
    await db.commit()
    await db.refresh(disposal)
    return _present(
        disposal,
        asset_name=asset.name,
        asset_code=asset.asset_code,
        requester_name=_label(current_user),
        approver_name=None,
    )


@router.get("", response_model=DisposalListResponse)
async def list_disposals(
    status_filter: str | None = Query(default=None, alias="status", max_length=20),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
    ctx: PermissionContext = Depends(get_permission_context),
):
    """报废处置单列表（按资产数据范围过滤，分页）"""
    clauses: list = [Asset.deleted_at.is_(None)]
    if status_filter:
        if status_filter not in disposal_service.STATUSES:
            raise HTTPException(status_code=422, detail=f"无效的状态：{status_filter}")
        clauses.append(AssetDisposal.status == status_filter)
    scope = await asset_scope_condition(db, ctx)
    if scope is not None:
        clauses.append(scope)

    total = int(
        await db.scalar(
            select(func.count(AssetDisposal.id))
            .join(Asset, Asset.id == AssetDisposal.asset_id)
            .where(*clauses)
        )
        or 0
    )
    rows = (
        await db.execute(
            select(AssetDisposal, Asset.name, Asset.asset_code)
            .join(Asset, Asset.id == AssetDisposal.asset_id)
            .where(*clauses)
            .order_by(AssetDisposal.created_at.desc(), AssetDisposal.id.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    ).all()

    user_ids: set[int] = set()
    for disposal, _name, _code in rows:
        user_ids.add(disposal.requested_by)
        user_ids.add(disposal.approved_by)
    names = await _user_names(db, user_ids)

    return {
        "total": total,
        "items": [
            _present(
                disposal,
                asset_name=asset_name,
                asset_code=asset_code,
                requester_name=names.get(disposal.requested_by),
                approver_name=names.get(disposal.approved_by) if disposal.approved_by else None,
            )
            for disposal, asset_name, asset_code in rows
        ],
    }


@router.get("/{disposal_id}", response_model=DisposalResponse)
async def get_disposal(
    disposal_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
    ctx: PermissionContext = Depends(get_permission_context),
):
    """报废处置单详情"""
    disposal, asset = await _get_visible_disposal(db, ctx, disposal_id)
    names = await _user_names(db, {disposal.requested_by, disposal.approved_by})
    return _present(
        disposal,
        asset_name=asset.name,
        asset_code=asset.asset_code,
        requester_name=names.get(disposal.requested_by),
        approver_name=names.get(disposal.approved_by) if disposal.approved_by else None,
    )


@router.post("/{disposal_id}/approve", response_model=DisposalResponse)
async def approve_disposal(
    disposal_id: int,
    payload: DisposalApproveRequest | None = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
    ctx: PermissionContext = Depends(get_permission_context),
):
    """审批通过（pending → approved），申请人不得自审"""
    disposal, asset = await _get_visible_disposal(db, ctx, disposal_id)
    await disposal_service.approve_disposal(
        db,
        disposal,
        current_user,
        asset=asset,
        comment=payload.comment if payload else None,
    )
    await db.commit()
    await db.refresh(disposal)
    names = await _user_names(db, {disposal.requested_by, disposal.approved_by})
    return _present(
        disposal,
        asset_name=asset.name,
        asset_code=asset.asset_code,
        requester_name=names.get(disposal.requested_by),
        approver_name=names.get(disposal.approved_by) if disposal.approved_by else None,
    )


@router.post("/{disposal_id}/reject", response_model=DisposalResponse)
async def reject_disposal(
    disposal_id: int,
    payload: DisposalRejectRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
    ctx: PermissionContext = Depends(get_permission_context),
):
    """驳回（pending → rejected），必须填写驳回原因"""
    disposal, asset = await _get_visible_disposal(db, ctx, disposal_id)
    await disposal_service.reject_disposal(
        db, disposal, current_user, comment=payload.comment, asset=asset
    )
    await db.commit()
    await db.refresh(disposal)
    names = await _user_names(db, {disposal.requested_by, disposal.approved_by})
    return _present(
        disposal,
        asset_name=asset.name,
        asset_code=asset.asset_code,
        requester_name=names.get(disposal.requested_by),
        approver_name=names.get(disposal.approved_by) if disposal.approved_by else None,
    )


@router.post("/{disposal_id}/complete", response_model=DisposalResponse)
async def complete_disposal(
    disposal_id: int,
    payload: DisposalCompleteRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
    ctx: PermissionContext = Depends(get_permission_context),
):
    """完成处置（approved → completed）：资产置为 scrapped，写两条审计"""
    disposal, asset = await _get_visible_disposal(db, ctx, disposal_id)
    await disposal_service.complete_disposal(
        db,
        disposal,
        asset,
        current_user,
        method=payload.method,
        residual_value=payload.residual_value,
        disposed_at=payload.disposed_at,
        note=payload.note,
    )
    await db.commit()
    await db.refresh(disposal)
    names = await _user_names(db, {disposal.requested_by, disposal.approved_by})
    return _present(
        disposal,
        asset_name=asset.name,
        asset_code=asset.asset_code,
        requester_name=names.get(disposal.requested_by),
        approver_name=names.get(disposal.approved_by) if disposal.approved_by else None,
    )
