"""Purchase request and approval state machine.

Both records move together inside one transaction: an approval decision that
does not update the purchase request leaves the request un-actionable, which is
exactly the defect this module removes.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.rbac import PermissionContext
from app.models.approval_flow import ApprovalFlow
from app.models.approval_instance import ApprovalInstance
from app.models.models import (
    Asset,
    AssetStatus,
    PurchaseRequest,
    PurchaseRequestStatus,
)
from app.services.audit_service import log_action
from app.services.sequences import next_asset_code, next_instance_no

DEFAULT_FLOW_CODE = "PURCHASE_DEFAULT"
BIZ_TYPE = "purchase_request"


def _now() -> datetime:
    return datetime.now(timezone.utc)


async def get_default_flow(db: AsyncSession) -> ApprovalFlow | None:
    result = await db.execute(
        select(ApprovalFlow)
        .where(
            ApprovalFlow.applicable_to == BIZ_TYPE,
            ApprovalFlow.is_active.is_(True),
        )
        .order_by(ApprovalFlow.id)
        .limit(1)
    )
    return result.scalar_one_or_none()


async def lock_purchase_request(db: AsyncSession, request_id: int) -> PurchaseRequest | None:
    result = await db.execute(
        select(PurchaseRequest).where(PurchaseRequest.id == request_id).with_for_update()
    )
    return result.scalar_one_or_none()


async def lock_instance(db: AsyncSession, instance_id: int) -> ApprovalInstance | None:
    result = await db.execute(
        select(ApprovalInstance).where(ApprovalInstance.id == instance_id).with_for_update()
    )
    return result.scalar_one_or_none()


def step_role(flow: ApprovalFlow | None, step: int) -> str | None:
    for entry in (flow.steps if flow else None) or []:
        if not isinstance(entry, dict):
            continue
        if int(entry.get("step", 0)) == step:
            role = entry.get("role")
            return str(role) if role else None
    return None


def _actor_name(actor: Any) -> str | None:
    return getattr(actor, "full_name", None) or getattr(actor, "username", None)


async def submit(
    db: AsyncSession,
    pr: PurchaseRequest,
    actor: Any,
    *,
    comment: str | None = None,
) -> ApprovalInstance:
    """draft/rejected -> pending, creating the approval instance."""
    if pr.status not in (PurchaseRequestStatus.DRAFT, PurchaseRequestStatus.REJECTED):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="只有草稿或被驳回的申请可以提交审批",
        )
    flow = await get_default_flow(db)
    if flow is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="尚未配置启用的采购审批流程，请联系管理员",
        )

    steps = flow.steps if isinstance(flow.steps, list) else []
    pr.status = PurchaseRequestStatus.PENDING
    pr.approver_comment = None

    instance = ApprovalInstance(
        flow_id=flow.id,
        instance_no=await next_instance_no(db),
        biz_type=BIZ_TYPE,
        biz_id=pr.id,
        applicant_id=actor.id,
        applicant_name=_actor_name(actor),
        current_step=1,
        total_steps=max(1, len(steps)),
        status="pending",
        approval_chain=[],
    )
    db.add(instance)
    await db.flush()

    await log_action(
        db,
        biz_type="purchase_requests",
        biz_id=pr.id,
        action="SUBMIT",
        actor=actor,
        after={"status": pr.status.value, "instance_no": instance.instance_no},
        summary=f"提交采购申请审批：{pr.title}（{instance.instance_no}）",
    )
    return instance


async def _assert_can_act(
    flow: ApprovalFlow | None, instance: ApprovalInstance, actor: Any, ctx: PermissionContext
) -> None:
    if instance.applicant_id == actor.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="不能审批自己提交的申请"
        )
    role = step_role(flow, instance.current_step)
    if role and not ctx.is_superuser and role not in ctx.roles:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"当前审批步骤需要角色：{role}",
        )


async def approve(
    db: AsyncSession,
    instance: ApprovalInstance,
    actor: Any,
    ctx: PermissionContext,
    *,
    comment: str | None = None,
) -> ApprovalInstance:
    if instance.status != "pending":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="只能处理待审批的申请"
        )
    flow = await db.get(ApprovalFlow, instance.flow_id) if instance.flow_id else None
    await _assert_can_act(flow, instance, actor, ctx)

    chain = list(instance.approval_chain or [])
    chain.append(
        {
            "step": instance.current_step,
            "approver": _actor_name(actor),
            "approver_id": actor.id,
            "action": "approve",
            "comment": comment,
            "time": _now().isoformat(),
        }
    )
    instance.approval_chain = chain

    total_steps = instance.total_steps or 1
    if instance.current_step >= total_steps:
        instance.status = "approved"
        pr = await lock_purchase_request(db, instance.biz_id)
        if pr is not None and pr.status == PurchaseRequestStatus.PENDING:
            pr.status = PurchaseRequestStatus.APPROVED
            pr.approved_at = _now()
            pr.approver_comment = comment
            await log_action(
                db,
                biz_type="purchase_requests",
                biz_id=pr.id,
                action="APPROVE",
                actor=actor,
                before={"status": PurchaseRequestStatus.PENDING.value},
                after={"status": pr.status.value},
                summary=f"采购申请审批通过：{pr.title}",
            )
    else:
        instance.current_step += 1

    await db.flush()
    return instance


async def reject(
    db: AsyncSession,
    instance: ApprovalInstance,
    actor: Any,
    ctx: PermissionContext,
    *,
    comment: str | None = None,
) -> ApprovalInstance:
    if instance.status != "pending":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="只能处理待审批的申请"
        )
    flow = await db.get(ApprovalFlow, instance.flow_id) if instance.flow_id else None
    await _assert_can_act(flow, instance, actor, ctx)

    chain = list(instance.approval_chain or [])
    chain.append(
        {
            "step": instance.current_step,
            "approver": _actor_name(actor),
            "approver_id": actor.id,
            "action": "reject",
            "comment": comment,
            "time": _now().isoformat(),
        }
    )
    instance.approval_chain = chain
    instance.status = "rejected"

    pr = await lock_purchase_request(db, instance.biz_id)
    if pr is not None and pr.status == PurchaseRequestStatus.PENDING:
        pr.status = PurchaseRequestStatus.REJECTED
        pr.approver_comment = comment
        await log_action(
            db,
            biz_type="purchase_requests",
            biz_id=pr.id,
            action="REJECT",
            actor=actor,
            before={"status": PurchaseRequestStatus.PENDING.value},
            after={"status": pr.status.value, "comment": comment},
            summary=f"采购申请被驳回：{pr.title}",
        )

    await db.flush()
    return instance


async def mark_purchased(
    db: AsyncSession,
    pr: PurchaseRequest,
    actor: Any,
    *,
    actual_price: Any = None,
    asset_code_prefix: str = "AST",
) -> list[Asset]:
    """approved -> purchased, creating one asset per requested unit.

    The purchase request's `quantity` decides how many asset records are created
    (each with its own asset code and a `purchase_request_id` back-reference).
    All assets and both audit entries share the caller's transaction.
    """
    if pr.status != PurchaseRequestStatus.APPROVED:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="只能对已审批通过的申请执行采购入库"
        )
    if pr.category_id is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="采购申请未指定分类，无法入库",
        )

    pr.status = PurchaseRequestStatus.PURCHASED
    purchased_at = _now()
    pr.purchased_at = purchased_at
    if actual_price is not None:
        pr.actual_price = actual_price
    unit_price = pr.actual_price if pr.actual_price is not None else pr.estimated_price

    quantity = max(int(pr.quantity or 1), 1)
    description = f"来源于采购申请单：{pr.title}（{pr.id}）"
    assets: list[Asset] = []
    for index in range(1, quantity + 1):
        asset = Asset(
            name=pr.title if index == 1 else f"{pr.title} #{index}",
            asset_code=await next_asset_code(db, asset_code_prefix),
            category_id=pr.category_id,
            supplier_id=pr.supplier_id,
            status=AssetStatus.IDLE,
            purchase_date=purchased_at.date(),
            purchase_price=unit_price,
            region=pr.region,
            description=description,
            purchase_request_id=pr.id,
        )
        db.add(asset)
        assets.append(asset)
    await db.flush()

    for asset in assets:
        await log_action(
            db,
            biz_type="assets",
            biz_id=asset.id,
            action="CREATE",
            actor=actor,
            after={
                "id": asset.id,
                "name": asset.name,
                "asset_code": asset.asset_code,
                "purchase_request_id": pr.id,
            },
            asset_code=asset.asset_code,
            summary=f"采购入库自动创建资产：{asset.name}",
        )
    await log_action(
        db,
        biz_type="purchase_requests",
        biz_id=pr.id,
        action="PURCHASE",
        actor=actor,
        before={"status": PurchaseRequestStatus.APPROVED.value},
        after={
            "status": pr.status.value,
            "asset_codes": [asset.asset_code for asset in assets],
            "count": len(assets),
        },
        summary=f"采购完成并入库：{pr.title}（共 {len(assets)} 件）",
    )
    return assets
