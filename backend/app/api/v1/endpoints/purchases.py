"""Purchase requests: draft -> submit -> approve -> purchase."""
from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import get_current_active_user, get_permission_context
from app.core.database import get_db
from app.core.rbac import (
    PermissionContext,
    can_see_all_purchases,
    purchase_scope_condition,
)
from app.models.models import (
    Asset,
    Category,
    PurchaseRequest,
    PurchaseRequestStatus,
    Supplier,
    User,
)
from app.models.system_settings import SystemSettings
from app.schemas.schemas import (
    PurchaseActionRequest,
    PurchaseAssetSummary,
    PurchaseRequestCreate,
    PurchaseRequestListResponse,
    PurchaseRequestResponse,
    PurchaseRequestUpdate,
)
from app.services import purchase_service
from app.services.audit_service import log_action, snapshot

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/purchase-requests", tags=["采购管理"])

_PR_FIELDS = [
    "title", "description", "category_id", "supplier_id", "quantity",
    "estimated_price", "actual_price", "status", "region", "requester_id",
]


def _to_response(pr: PurchaseRequest) -> PurchaseRequestResponse:
    return PurchaseRequestResponse.model_validate(pr)


def _asset_summary(asset: Asset) -> PurchaseAssetSummary:
    return PurchaseAssetSummary.model_validate(asset)


async def _get_visible_or_404(
    db: AsyncSession, request_id: int, ctx: PermissionContext
) -> PurchaseRequest:
    result = await db.execute(
        select(PurchaseRequest).where(PurchaseRequest.id == request_id)
    )
    pr = result.scalar_one_or_none()
    if pr is None:
        raise HTTPException(status_code=404, detail="采购申请不存在")
    if not can_see_all_purchases(ctx) and pr.requester_id != ctx.user_id:
        # Do not disclose the existence of other people's requests.
        raise HTTPException(status_code=404, detail="采购申请不存在")
    return pr


async def _validate_refs(
    db: AsyncSession, category_id: int | None, supplier_id: int | None
) -> None:
    if category_id is not None and await db.get(Category, category_id) is None:
        raise HTTPException(status_code=404, detail="分类不存在")
    if supplier_id is not None and await db.get(Supplier, supplier_id) is None:
        raise HTTPException(status_code=404, detail="供应商不存在")


@router.get("", response_model=PurchaseRequestListResponse)
async def list_purchase_requests(
    keyword: str | None = Query(default=None, max_length=100),
    status_filter: str | None = Query(default=None, alias="status", max_length=30),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
    ctx: PermissionContext = Depends(get_permission_context),
) -> PurchaseRequestListResponse:
    clauses = []
    if keyword:
        like = f"%{keyword.strip()}%"
        clauses.append(
            PurchaseRequest.title.ilike(like) | PurchaseRequest.description.ilike(like)
        )
    if status_filter:
        try:
            clauses.append(PurchaseRequest.status == PurchaseRequestStatus(status_filter))
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=f"无效的状态：{status_filter}") from exc
    scope = purchase_scope_condition(ctx, PurchaseRequest)
    if scope is not None:
        clauses.append(scope)

    total = int(
        (
            await db.execute(
                select(func.count()).select_from(PurchaseRequest).where(*clauses)
            )
        ).scalar_one()
    )
    rows = (
        await db.execute(
            select(PurchaseRequest)
            .where(*clauses)
            .order_by(PurchaseRequest.created_at.desc(), PurchaseRequest.id.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    ).scalars().all()
    return PurchaseRequestListResponse(total=total, items=[_to_response(r) for r in rows])


@router.get("/pending", response_model=PurchaseRequestListResponse)
async def list_pending_requests(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
    _ctx: PermissionContext = Depends(get_permission_context),
) -> PurchaseRequestListResponse:
    clause = PurchaseRequest.status == PurchaseRequestStatus.PENDING
    total = int(
        (
            await db.execute(
                select(func.count()).select_from(PurchaseRequest).where(clause)
            )
        ).scalar_one()
    )
    rows = (
        await db.execute(
            select(PurchaseRequest)
            .where(clause)
            .order_by(PurchaseRequest.created_at.desc(), PurchaseRequest.id.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    ).scalars().all()
    return PurchaseRequestListResponse(total=total, items=[_to_response(r) for r in rows])


@router.get("/{request_id}/assets", response_model=list[PurchaseAssetSummary])
async def list_purchase_request_assets(
    request_id: int,
    db: AsyncSession = Depends(get_db),
    ctx: PermissionContext = Depends(get_permission_context),
) -> list[PurchaseAssetSummary]:
    """该采购申请入库生成的资产（遵守采购可见范围，不可见即 404）。"""
    stmt = select(PurchaseRequest).where(PurchaseRequest.id == request_id)
    scope = purchase_scope_condition(ctx, PurchaseRequest)
    if scope is not None:
        stmt = stmt.where(scope)
    pr = (await db.execute(stmt)).scalar_one_or_none()
    if pr is None:
        raise HTTPException(status_code=404, detail="采购申请不存在")

    rows = (
        await db.execute(
            select(Asset)
            .where(Asset.purchase_request_id == pr.id)
            .order_by(Asset.id)
        )
    ).scalars().all()
    return [_asset_summary(asset) for asset in rows]


@router.get("/{request_id}", response_model=PurchaseRequestResponse)
async def get_purchase_request(
    request_id: int,
    db: AsyncSession = Depends(get_db),
    ctx: PermissionContext = Depends(get_permission_context),
) -> PurchaseRequestResponse:
    return _to_response(await _get_visible_or_404(db, request_id, ctx))


@router.post("", response_model=PurchaseRequestResponse, status_code=201)
async def create_purchase_request(
    request_in: PurchaseRequestCreate,
    db: AsyncSession = Depends(get_db),
    actor: User = Depends(get_current_active_user),
    _ctx: PermissionContext = Depends(get_permission_context),
) -> PurchaseRequestResponse:
    await _validate_refs(db, request_in.category_id, request_in.supplier_id)

    pr = PurchaseRequest(
        **request_in.model_dump(),
        requester_id=actor.id,
        status=PurchaseRequestStatus.DRAFT,
    )
    db.add(pr)
    await db.flush()
    await log_action(
        db,
        biz_type="purchase_requests",
        biz_id=pr.id,
        action="CREATE",
        actor=actor,
        after=snapshot(pr, _PR_FIELDS),
        summary=f"创建采购申请：{pr.title}",
    )
    await db.commit()
    await db.refresh(pr)
    return _to_response(pr)


@router.put("/{request_id}", response_model=PurchaseRequestResponse)
async def update_purchase_request(
    request_id: int,
    request_in: PurchaseRequestUpdate,
    db: AsyncSession = Depends(get_db),
    actor: User = Depends(get_current_active_user),
    ctx: PermissionContext = Depends(get_permission_context),
) -> PurchaseRequestResponse:
    pr = await _get_visible_or_404(db, request_id, ctx)
    if pr.requester_id != actor.id and not ctx.has("purchases:approve"):
        raise HTTPException(status_code=403, detail="无权修改此申请")
    if pr.status not in (PurchaseRequestStatus.DRAFT, PurchaseRequestStatus.REJECTED):
        raise HTTPException(status_code=400, detail="只有草稿或被驳回的申请可以修改")

    changes = request_in.model_dump(exclude_unset=True)
    await _validate_refs(db, changes.get("category_id"), changes.get("supplier_id"))

    before = snapshot(pr, _PR_FIELDS)
    for key, value in changes.items():
        setattr(pr, key, value)

    await log_action(
        db,
        biz_type="purchase_requests",
        biz_id=pr.id,
        action="UPDATE",
        actor=actor,
        before=before,
        after=snapshot(pr, _PR_FIELDS),
        summary=f"更新采购申请：{pr.title}",
    )
    await db.commit()
    await db.refresh(pr)
    return _to_response(pr)


@router.delete("/{request_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_purchase_request(
    request_id: int,
    db: AsyncSession = Depends(get_db),
    actor: User = Depends(get_current_active_user),
    ctx: PermissionContext = Depends(get_permission_context),
) -> None:
    pr = await _get_visible_or_404(db, request_id, ctx)
    if pr.requester_id != actor.id and not ctx.has("purchases:approve"):
        raise HTTPException(status_code=403, detail="无权删除此申请")
    if pr.status != PurchaseRequestStatus.DRAFT:
        raise HTTPException(status_code=400, detail="只有草稿状态的申请可以删除")

    await log_action(
        db,
        biz_type="purchase_requests",
        biz_id=pr.id,
        action="DELETE",
        actor=actor,
        before=snapshot(pr, _PR_FIELDS),
        summary=f"删除采购申请：{pr.title}",
    )
    await db.delete(pr)
    await db.commit()


@router.post("/{request_id}/submit")
async def submit_purchase_request(
    request_id: int,
    db: AsyncSession = Depends(get_db),
    actor: User = Depends(get_current_active_user),
    ctx: PermissionContext = Depends(get_permission_context),
) -> dict:
    pr = await purchase_service.lock_purchase_request(db, request_id)
    if pr is None:
        raise HTTPException(status_code=404, detail="采购申请不存在")
    if pr.requester_id != actor.id and not ctx.has("purchases:approve"):
        raise HTTPException(status_code=403, detail="只能提交自己创建的申请")

    instance = await purchase_service.submit(db, pr, actor)
    await db.commit()
    await db.refresh(pr)
    await db.refresh(instance)
    return {
        "purchase_request": _to_response(pr),
        "approval_instance": {
            "id": instance.id,
            "instance_no": instance.instance_no,
            "status": instance.status,
            "current_step": instance.current_step,
            "total_steps": instance.total_steps,
        },
    }


@router.post("/{request_id}/purchase")
async def mark_as_purchased(
    request_id: int,
    payload: PurchaseActionRequest | None = None,
    db: AsyncSession = Depends(get_db),
    actor: User = Depends(get_current_active_user),
    _ctx: PermissionContext = Depends(get_permission_context),
) -> dict:
    """approved -> purchased, creating the asset in the same transaction."""
    pr = await purchase_service.lock_purchase_request(db, request_id)
    if pr is None:
        raise HTTPException(status_code=404, detail="采购申请不存在")

    settings_row = await db.get(SystemSettings, 1)
    prefix = (settings_row.asset_code_prefix if settings_row else None) or "AST"

    assets = await purchase_service.mark_purchased(
        db,
        pr,
        actor,
        actual_price=payload.actual_price if payload else None,
        asset_code_prefix=prefix,
    )
    await db.commit()
    await db.refresh(pr)
    return {
        "purchase_request": _to_response(pr),
        "assets": [_asset_summary(asset) for asset in assets],
    }
