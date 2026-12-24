"""Asset disposal state machine.

    pending -> approved -> completed
    pending -> rejected

Only :func:`complete_disposal` turns an asset into ``scrapped``; that is the one
legal entry point, so every scrapped asset has a reason, an approver and a
disposal method behind it. The requester may not approve their own request, and
completing writes two audit entries (the disposal change and the asset scrap) in
the same transaction. Services never commit.
"""
from __future__ import annotations

from datetime import datetime, timezone

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.lifecycle import AssetDisposal
from app.models.models import AssetStatus
from app.services.audit_service import log_action, snapshot

BIZ_TYPE = "asset_disposals"
ASSET_BIZ_TYPE = "assets"

STATUSES: tuple[str, ...] = ("pending", "approved", "rejected", "completed")
OPEN_STATUSES: tuple[str, ...] = ("pending", "approved")
METHODS: tuple[str, ...] = ("sale", "donation", "destruction", "recycle", "return_to_vendor")

SNAPSHOT_FIELDS = [
    "asset_id",
    "status",
    "reason",
    "method",
    "residual_value",
    "requested_by",
    "approved_by",
    "approved_at",
    "approver_comment",
    "disposed_at",
    "note",
]


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _status_value(value) -> str | None:
    """Asset status may be an AssetStatus enum or already a plain string."""
    if value is None:
        return None
    return getattr(value, "value", value)


# --------------------------------------------------------------------------- #
# Queries
# --------------------------------------------------------------------------- #
async def has_open_disposal(db: AsyncSession, asset_id: int) -> bool:
    """A second request for the same asset while one is still pending/approved."""
    count = await db.scalar(
        select(func.count(AssetDisposal.id)).where(
            AssetDisposal.asset_id == asset_id,
            AssetDisposal.status.in_(OPEN_STATUSES),
        )
    )
    return bool(count)


# --------------------------------------------------------------------------- #
# State machine
# --------------------------------------------------------------------------- #
def ensure_disposable(asset) -> None:
    """The asset must exist, not be soft-deleted and not already be scrapped."""
    if asset is None or getattr(asset, "deleted_at", None) is not None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="资产不存在")
    if _status_value(asset.status) == AssetStatus.SCRAPPED.value:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="该资产已报废，不能重复申请"
        )


async def create_disposal(db: AsyncSession, *, asset, payload, actor) -> AssetDisposal:
    """Create a pending disposal request for an asset."""
    ensure_disposable(asset)
    if await has_open_disposal(db, asset.id):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="该资产已有未完成的报废处置单",
        )

    disposal = AssetDisposal(
        asset_id=asset.id,
        status="pending",
        reason=payload.reason,
        method=payload.method,
        residual_value=payload.residual_value,
        note=payload.note,
        requested_by=actor.id,
    )
    db.add(disposal)
    await db.flush()

    await log_action(
        db,
        biz_type=BIZ_TYPE,
        biz_id=disposal.id,
        action="CREATE",
        actor=actor,
        after=snapshot(disposal, SNAPSHOT_FIELDS),
        asset_code=getattr(asset, "asset_code", None),
        summary=f"发起报废处置申请：{asset.name}（{asset.asset_code}）",
    )
    return disposal


async def approve_disposal(
    db: AsyncSession, disposal: AssetDisposal, actor, *, asset=None, comment: str | None = None
) -> AssetDisposal:
    """pending -> approved. Self-approval is refused."""
    if disposal.status != "pending":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="只能审批待处理的报废处置单"
        )
    if disposal.requested_by == actor.id:
        # Same status code as the approval-instance self-approval guard, so the
        # UI and the tests can treat "you may not approve your own request"
        # uniformly across purchase approvals and disposals.
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="不能审批自己提交的报废处置单"
        )

    before = snapshot(disposal, SNAPSHOT_FIELDS)
    disposal.status = "approved"
    disposal.approved_by = actor.id
    disposal.approved_at = _now()
    disposal.approver_comment = comment
    await db.flush()

    await log_action(
        db,
        biz_type=BIZ_TYPE,
        biz_id=disposal.id,
        action="APPROVE",
        actor=actor,
        before=before,
        after=snapshot(disposal, SNAPSHOT_FIELDS),
        asset_code=getattr(asset, "asset_code", None),
        summary=f"报废处置审批通过：{getattr(asset, 'name', disposal.asset_id)}",
    )
    return disposal


async def reject_disposal(
    db: AsyncSession, disposal: AssetDisposal, actor, *, comment: str, asset=None
) -> AssetDisposal:
    """pending -> rejected. The rejecting user is recorded as the approver."""
    if disposal.status != "pending":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="只能审批待处理的报废处置单"
        )
    if not (comment or "").strip():
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="驳回必须填写原因")

    before = snapshot(disposal, SNAPSHOT_FIELDS)
    disposal.status = "rejected"
    disposal.approved_by = actor.id
    disposal.approved_at = _now()
    disposal.approver_comment = comment
    await db.flush()

    await log_action(
        db,
        biz_type=BIZ_TYPE,
        biz_id=disposal.id,
        action="REJECT",
        actor=actor,
        before=before,
        after=snapshot(disposal, SNAPSHOT_FIELDS),
        asset_code=getattr(asset, "asset_code", None),
        summary=f"报废处置被驳回：{getattr(asset, 'name', disposal.asset_id)}",
    )
    return disposal


async def complete_disposal(
    db: AsyncSession,
    disposal: AssetDisposal,
    asset,
    actor,
    *,
    method: str,
    residual_value=None,
    disposed_at: datetime | None = None,
    note: str | None = None,
) -> AssetDisposal:
    """approved -> completed; the asset becomes `scrapped` (sole legal entry)."""
    if disposal.status != "approved":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="只有已审批通过的报废处置单可以完成处置",
        )
    if method not in METHODS:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="无效的处置方式")
    if _status_value(asset.status) == AssetStatus.SCRAPPED.value:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="该资产已处于报废状态"
        )

    when = disposed_at or _now()
    before_disposal = snapshot(disposal, SNAPSHOT_FIELDS)
    before_asset = {
        "status": _status_value(asset.status),
        "scrapped_at": asset.scrapped_at.isoformat() if asset.scrapped_at else None,
    }

    disposal.status = "completed"
    disposal.method = method
    if residual_value is not None:
        disposal.residual_value = residual_value
    disposal.disposed_at = when
    if note is not None:
        disposal.note = note

    asset.status = AssetStatus.SCRAPPED
    asset.scrapped_at = when
    await db.flush()

    await log_action(
        db,
        biz_type=BIZ_TYPE,
        biz_id=disposal.id,
        action="COMPLETE",
        actor=actor,
        before=before_disposal,
        after=snapshot(disposal, SNAPSHOT_FIELDS),
        asset_code=asset.asset_code,
        summary=f"完成报废处置：{asset.name}（{asset.asset_code}），方式：{method}",
    )
    await log_action(
        db,
        biz_type=ASSET_BIZ_TYPE,
        biz_id=asset.id,
        action="SCRAP",
        actor=actor,
        before=before_asset,
        after={
            "status": AssetStatus.SCRAPPED.value,
            "scrapped_at": when.isoformat(),
            "disposal_id": disposal.id,
            "method": method,
            "reason": disposal.reason,
        },
        asset_code=asset.asset_code,
        summary=f"资产报废：{asset.name}（{asset.asset_code}），处置单 #{disposal.id}",
    )
    return disposal
