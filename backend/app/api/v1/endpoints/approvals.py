"""Approval flows (configuration) and approval instances (execution)."""
from __future__ import annotations

import logging
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import get_current_active_user, get_permission_context
from app.core.database import get_db
from app.core.rbac import PermissionContext
from app.models.approval_flow import ApprovalFlow
from app.models.approval_instance import ApprovalInstance
from app.models.models import PurchaseRequest, User
from app.services import purchase_service
from app.services.audit_service import log_action, snapshot

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/approval-instances", tags=["审批管理"])
approval_flows_router = APIRouter(prefix="/approval-flows", tags=["审批流程"])


# ============ Schemas ============
class ApprovalStep(BaseModel):
    step: int = Field(..., ge=1)
    role: str = Field(..., min_length=1, max_length=50)
    threshold: float | None = Field(default=None, ge=0)


class ApprovalFlowBase(BaseModel):
    name: str = Field(..., min_length=1, max_length=200)
    flow_code: str = Field(..., min_length=1, max_length=50)
    applicable_to: str = Field(..., min_length=1, max_length=50)
    steps: list[ApprovalStep] = Field(..., min_length=1)
    is_active: bool = True


class ApprovalFlowCreate(ApprovalFlowBase):
    pass


class ApprovalFlowUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    steps: list[ApprovalStep] | None = None
    is_active: bool | None = None


class ApprovalFlowResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    flow_code: str
    applicable_to: str
    steps: list[dict[str, Any]]
    is_active: bool
    created_at: datetime


class ApprovalFlowListResponse(BaseModel):
    total: int
    items: list[ApprovalFlowResponse]


class ApprovalInstanceResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    flow_id: int | None
    instance_no: str
    biz_type: str
    biz_id: int
    applicant_id: int | None
    applicant_name: str | None
    current_step: int
    status: str
    approval_chain: list[dict[str, Any]]
    total_steps: int | None
    created_at: datetime
    biz_title: str | None = None
    biz_price: float | None = None


class ApprovalInstanceListResponse(BaseModel):
    total: int
    items: list[ApprovalInstanceResponse]


class ApprovalActionRequest(BaseModel):
    comment: str | None = Field(default=None, max_length=1000)


_FLOW_FIELDS = ["name", "flow_code", "applicable_to", "steps", "is_active"]


def _steps_payload(steps: list[ApprovalStep]) -> list[dict[str, Any]]:
    ordered = sorted(steps, key=lambda s: s.step)
    for index, step in enumerate(ordered, start=1):
        if step.step != index:
            raise HTTPException(
                status_code=422, detail=f"审批步骤必须从 1 连续编号（缺少第 {index} 步）"
            )
    return [step.model_dump() for step in ordered]


async def _enrich(
    items: list[ApprovalInstance], db: AsyncSession
) -> list[ApprovalInstanceResponse]:
    """Attach the business title/price in one batched query (no N+1)."""
    pr_ids = [i.biz_id for i in items if i.biz_type == "purchase_request" and i.biz_id]
    pr_map: dict[int, PurchaseRequest] = {}
    if pr_ids:
        result = await db.execute(
            select(PurchaseRequest).where(PurchaseRequest.id.in_(set(pr_ids)))
        )
        pr_map = {pr.id: pr for pr in result.scalars().all()}

    out: list[ApprovalInstanceResponse] = []
    for item in items:
        pr = pr_map.get(item.biz_id) if item.biz_type == "purchase_request" else None
        price = None
        if pr is not None:
            raw = pr.actual_price if pr.actual_price is not None else pr.estimated_price
            price = float(raw) if raw is not None else None
        out.append(
            ApprovalInstanceResponse(
                id=item.id,
                flow_id=item.flow_id,
                instance_no=item.instance_no,
                biz_type=item.biz_type,
                biz_id=item.biz_id,
                applicant_id=item.applicant_id,
                applicant_name=item.applicant_name,
                current_step=item.current_step,
                status=item.status,
                approval_chain=item.approval_chain or [],
                total_steps=item.total_steps,
                created_at=item.created_at,
                biz_title=pr.title if pr else None,
                biz_price=price,
            )
        )
    return out


# ============ Approval flows ============
@approval_flows_router.get("", response_model=ApprovalFlowListResponse)
async def list_approval_flows(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
    _ctx: PermissionContext = Depends(get_permission_context),
) -> ApprovalFlowListResponse:
    total = int(
        (await db.execute(select(func.count()).select_from(ApprovalFlow))).scalar_one()
    )
    rows = (
        await db.execute(
            select(ApprovalFlow)
            .order_by(ApprovalFlow.id)
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    ).scalars().all()
    return ApprovalFlowListResponse(
        total=total, items=[ApprovalFlowResponse.model_validate(f) for f in rows]
    )


@approval_flows_router.post("", response_model=ApprovalFlowResponse, status_code=201)
async def create_approval_flow(
    flow_in: ApprovalFlowCreate,
    db: AsyncSession = Depends(get_db),
    actor: User = Depends(get_current_active_user),
    _ctx: PermissionContext = Depends(get_permission_context),
) -> ApprovalFlowResponse:
    exists = await db.execute(
        select(ApprovalFlow.id).where(ApprovalFlow.flow_code == flow_in.flow_code)
    )
    if exists.scalar_one_or_none() is not None:
        raise HTTPException(status_code=409, detail="流程编码已存在")

    flow = ApprovalFlow(
        name=flow_in.name,
        flow_code=flow_in.flow_code,
        applicable_to=flow_in.applicable_to,
        steps=_steps_payload(flow_in.steps),
        is_active=flow_in.is_active,
    )
    db.add(flow)
    await db.flush()
    await log_action(
        db,
        biz_type="approval_flows",
        biz_id=flow.id,
        action="CREATE",
        actor=actor,
        after=snapshot(flow, _FLOW_FIELDS),
        summary=f"创建审批流程：{flow.name}",
    )
    await db.commit()
    await db.refresh(flow)
    return ApprovalFlowResponse.model_validate(flow)


@approval_flows_router.get("/{flow_id}", response_model=ApprovalFlowResponse)
async def get_approval_flow(
    flow_id: int,
    db: AsyncSession = Depends(get_db),
    _ctx: PermissionContext = Depends(get_permission_context),
) -> ApprovalFlowResponse:
    flow = await db.get(ApprovalFlow, flow_id)
    if flow is None:
        raise HTTPException(status_code=404, detail="审批流程不存在")
    return ApprovalFlowResponse.model_validate(flow)


@approval_flows_router.put("/{flow_id}", response_model=ApprovalFlowResponse)
async def update_approval_flow(
    flow_id: int,
    flow_in: ApprovalFlowUpdate,
    db: AsyncSession = Depends(get_db),
    actor: User = Depends(get_current_active_user),
    _ctx: PermissionContext = Depends(get_permission_context),
) -> ApprovalFlowResponse:
    flow = await db.get(ApprovalFlow, flow_id)
    if flow is None:
        raise HTTPException(status_code=404, detail="审批流程不存在")

    if flow_in.steps is not None:
        inflight = await db.execute(
            select(func.count())
            .select_from(ApprovalInstance)
            .where(
                ApprovalInstance.flow_id == flow.id,
                ApprovalInstance.status == "pending",
            )
        )
        if int(inflight.scalar_one()) > 0:
            raise HTTPException(
                status_code=409, detail="该流程仍有在途审批，暂不能修改步骤"
            )

    before = snapshot(flow, _FLOW_FIELDS)
    if flow_in.name is not None:
        flow.name = flow_in.name
    if flow_in.steps is not None:
        flow.steps = _steps_payload(flow_in.steps)
    if flow_in.is_active is not None:
        flow.is_active = flow_in.is_active

    await log_action(
        db,
        biz_type="approval_flows",
        biz_id=flow.id,
        action="UPDATE",
        actor=actor,
        before=before,
        after=snapshot(flow, _FLOW_FIELDS),
        summary=f"更新审批流程：{flow.name}",
    )
    await db.commit()
    await db.refresh(flow)
    return ApprovalFlowResponse.model_validate(flow)


@approval_flows_router.delete("/{flow_id}")
async def deactivate_approval_flow(
    flow_id: int,
    db: AsyncSession = Depends(get_db),
    actor: User = Depends(get_current_active_user),
    _ctx: PermissionContext = Depends(get_permission_context),
) -> dict:
    flow = await db.get(ApprovalFlow, flow_id)
    if flow is None:
        raise HTTPException(status_code=404, detail="审批流程不存在")

    inflight = await db.execute(
        select(func.count())
        .select_from(ApprovalInstance)
        .where(ApprovalInstance.flow_id == flow.id, ApprovalInstance.status == "pending")
    )
    if int(inflight.scalar_one()) > 0:
        raise HTTPException(status_code=409, detail="该流程仍有在途审批，不能停用")

    flow.is_active = False
    await log_action(
        db,
        biz_type="approval_flows",
        biz_id=flow.id,
        action="DEACTIVATE",
        actor=actor,
        after=snapshot(flow, _FLOW_FIELDS),
        summary=f"停用审批流程：{flow.name}",
    )
    await db.commit()
    return {"message": "审批流程已停用"}


# ============ Approval instances ============
async def _instance_or_404(
    db: AsyncSession, instance_id: int, ctx: PermissionContext
) -> ApprovalInstance:
    instance = await db.get(ApprovalInstance, instance_id)
    if instance is None:
        raise HTTPException(status_code=404, detail="审批实例不存在")
    if not ctx.has("approvals:act") and instance.applicant_id != ctx.user_id:
        raise HTTPException(status_code=404, detail="审批实例不存在")
    return instance


@router.get("", response_model=ApprovalInstanceListResponse)
async def list_approval_instances(
    status_filter: str | None = Query(default=None, alias="status", max_length=30),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
    ctx: PermissionContext = Depends(get_permission_context),
) -> ApprovalInstanceListResponse:
    clauses = []
    if status_filter:
        clauses.append(ApprovalInstance.status == status_filter)
    if not ctx.has("approvals:act"):
        clauses.append(ApprovalInstance.applicant_id == ctx.user_id)

    total = int(
        (
            await db.execute(
                select(func.count()).select_from(ApprovalInstance).where(*clauses)
            )
        ).scalar_one()
    )
    rows = (
        await db.execute(
            select(ApprovalInstance)
            .where(*clauses)
            .order_by(ApprovalInstance.created_at.desc(), ApprovalInstance.id.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    ).scalars().all()
    return ApprovalInstanceListResponse(total=total, items=await _enrich(rows, db))


@router.get("/my-pending", response_model=ApprovalInstanceListResponse)
async def list_my_pending(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
    ctx: PermissionContext = Depends(get_permission_context),
) -> ApprovalInstanceListResponse:
    """Pending instances the caller may act on (own requests excluded)."""
    clauses = [
        ApprovalInstance.status == "pending",
        ApprovalInstance.applicant_id != ctx.user_id,
    ]
    rows = (
        await db.execute(
            select(ApprovalInstance)
            .where(*clauses)
            .order_by(ApprovalInstance.created_at.desc(), ApprovalInstance.id.desc())
        )
    ).scalars().all()

    flows = {
        flow.id: flow
        for flow in (await db.execute(select(ApprovalFlow))).scalars().all()
    }
    actionable = [
        instance
        for instance in rows
        if ctx.is_superuser
        or (role := purchase_service.step_role(flows.get(instance.flow_id), instance.current_step))
        is None
        or role in ctx.roles
    ]

    total = len(actionable)
    page_items = actionable[(page - 1) * page_size : page * page_size]
    return ApprovalInstanceListResponse(total=total, items=await _enrich(page_items, db))


@router.get("/my-applications", response_model=ApprovalInstanceListResponse)
async def list_my_applications(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
    ctx: PermissionContext = Depends(get_permission_context),
) -> ApprovalInstanceListResponse:
    clause = ApprovalInstance.applicant_id == ctx.user_id
    total = int(
        (
            await db.execute(
                select(func.count()).select_from(ApprovalInstance).where(clause)
            )
        ).scalar_one()
    )
    rows = (
        await db.execute(
            select(ApprovalInstance)
            .where(clause)
            .order_by(ApprovalInstance.created_at.desc(), ApprovalInstance.id.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    ).scalars().all()
    return ApprovalInstanceListResponse(total=total, items=await _enrich(rows, db))


@router.get("/my-history", response_model=ApprovalInstanceListResponse)
async def list_my_approvals(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
    ctx: PermissionContext = Depends(get_permission_context),
) -> ApprovalInstanceListResponse:
    """Instances the caller has approved or rejected."""
    clause = ApprovalInstance.approval_chain.contains([{"approver_id": ctx.user_id}])
    total = int(
        (
            await db.execute(
                select(func.count()).select_from(ApprovalInstance).where(clause)
            )
        ).scalar_one()
    )
    rows = (
        await db.execute(
            select(ApprovalInstance)
            .where(clause)
            .order_by(ApprovalInstance.created_at.desc(), ApprovalInstance.id.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    ).scalars().all()
    return ApprovalInstanceListResponse(total=total, items=await _enrich(rows, db))


@router.get("/{instance_id}", response_model=ApprovalInstanceResponse)
async def get_approval_instance(
    instance_id: int,
    db: AsyncSession = Depends(get_db),
    ctx: PermissionContext = Depends(get_permission_context),
) -> ApprovalInstanceResponse:
    instance = await _instance_or_404(db, instance_id, ctx)
    return (await _enrich([instance], db))[0]


@router.post("/{instance_id}/approve", response_model=ApprovalInstanceResponse)
async def approve_instance(
    instance_id: int,
    action: ApprovalActionRequest | None = None,
    db: AsyncSession = Depends(get_db),
    actor: User = Depends(get_current_active_user),
    ctx: PermissionContext = Depends(get_permission_context),
) -> ApprovalInstanceResponse:
    instance = await purchase_service.lock_instance(db, instance_id)
    if instance is None:
        raise HTTPException(status_code=404, detail="审批实例不存在")
    await purchase_service.approve(
        db, instance, actor, ctx, comment=action.comment if action else None
    )
    await db.commit()
    await db.refresh(instance)
    return (await _enrich([instance], db))[0]


@router.post("/{instance_id}/reject", response_model=ApprovalInstanceResponse)
async def reject_instance(
    instance_id: int,
    action: ApprovalActionRequest | None = None,
    db: AsyncSession = Depends(get_db),
    actor: User = Depends(get_current_active_user),
    ctx: PermissionContext = Depends(get_permission_context),
) -> ApprovalInstanceResponse:
    instance = await purchase_service.lock_instance(db, instance_id)
    if instance is None:
        raise HTTPException(status_code=404, detail="审批实例不存在")
    await purchase_service.reject(
        db, instance, actor, ctx, comment=action.comment if action else None
    )
    await db.commit()
    await db.refresh(instance)
    return (await _enrich([instance], db))[0]
