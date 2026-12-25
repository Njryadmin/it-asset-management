"""Rule/statistics advisory engine.

Produces suggestion cards without any model:

    {"key", "severity": "info"|"warning"|"critical", "title", "detail",
     "metric": int, "action": {"type": "navigate", "params": {...}}}

Every check is pure SQL, respects the caller's data scope (assets through
:func:`asset_scope_condition`, purchases through :func:`purchase_scope_condition`)
and skips itself when there is nothing to report (no empty/nagging cards).

``action`` is a navigation hint for the frontend: ``type`` is ``"navigate"`` and
``params`` carries ``{"path": ..., "query": {...}}``. The params are advisory —
the target page re-checks permissions itself.

A single failing check is logged and skipped so one unavailable table cannot
break the whole endpoint; the remaining cards are still returned.
"""
from __future__ import annotations

import logging
from datetime import date, datetime, timedelta, timezone
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.rbac import (
    PermissionContext,
    purchase_scope_condition,
)
from app.models import (
    Asset,
    AssetDisposal,
    AssetMaintenanceLog,
    AssetStatus,
    AssetTransferLog,
    PurchaseRequest,
    PurchaseRequestStatus,
    Stocktake,
    StocktakeItem,
)
from app.models.approval_instance import ApprovalInstance
from app.services.ai.semantic import (
    _as_utc,
    _money,
    asset_base_conditions,
)

logger = logging.getLogger(__name__)

SEVERITY_ORDER: dict[str, int] = {"critical": 0, "warning": 1, "info": 2}

_DEFAULT_SALVAGE_RATE = 5.0
_PENDING_BIZ_EXCLUDED = ("purchase_request", "asset_disposal", "disposal")


def _today() -> date:
    return datetime.now(timezone.utc).date()


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _card(
    key: str,
    severity: str,
    title: str,
    detail: str,
    metric: int,
    *,
    path: str,
    query: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        "key": key,
        "severity": severity,
        "title": title,
        "detail": detail,
        "metric": int(metric),
        "action": {"type": "navigate", "params": {"path": path, "query": query or {}}},
    }


# --------------------------------------------------------------------------- #
# Checks
# --------------------------------------------------------------------------- #
async def _check_warranty(db: AsyncSession, ctx: PermissionContext, today: date) -> list[dict]:
    conditions = await asset_base_conditions(db, ctx)
    conditions.extend(
        [
            Asset.warranty_expire_date.isnot(None),
            Asset.warranty_expire_date >= today,
            Asset.warranty_expire_date <= today + timedelta(days=30),
            Asset.status.in_((AssetStatus.IN_USE, AssetStatus.IDLE)),
        ]
    )
    row = (
        await db.execute(
            select(
                func.count(Asset.id).filter(
                    Asset.warranty_expire_date <= today + timedelta(days=7)
                ),
                func.count(Asset.id),
                func.coalesce(func.sum(Asset.purchase_price), 0),
                func.min(Asset.warranty_expire_date),
            )
            .select_from(Asset)
            .where(*conditions)
        )
    ).one()
    within_7, within_30 = int(row[0] or 0), int(row[1] or 0)
    if within_30 <= 0:
        return []
    nearest = row[3]
    severity = "critical" if within_7 > 0 else "warning"
    detail = (
        f"{within_30} 台在用/闲置资产将在 30 天内过保（其中 {within_7} 台 7 天内到期）"
        + (f"，最近到期日 {nearest}" if nearest else "")
        + f"，涉及原值 {_money(row[2]):.2f} 元。"
    )
    return [
        _card(
            "warranty_expiring_30d",
            severity,
            "30 天内过保资产",
            detail,
            within_30,
            path="/reminders",
        )
    ]


async def _check_idle(db: AsyncSession, ctx: PermissionContext, today: date) -> list[dict]:
    now = _now()
    cutoff = now - timedelta(days=90)
    conditions = await asset_base_conditions(db, ctx)
    conditions.extend([Asset.status == AssetStatus.IDLE, func.coalesce(Asset.updated_at, Asset.created_at) < cutoff])
    row = (
        await db.execute(
            select(
                func.count(Asset.id),
                func.coalesce(func.sum(Asset.purchase_price), 0),
            )
            .select_from(Asset)
            .where(*conditions)
        )
    ).one()
    count = int(row[0] or 0)
    if count <= 0:
        return []
    return [
        _card(
            "idle_over_90_days",
            "warning",
            "闲置超过 90 天的资产",
            f"{count} 台资产已闲置超过 90 天，原值合计 {_money(row[1]):.2f} 元，建议核实是否可调拨或进入处置流程。",
            count,
            path="/assets",
            query={"status": "idle", "idleDays": 90},
        )
    ]


async def _check_overdue_returns(db: AsyncSession, ctx: PermissionContext, today: date) -> list[dict]:
    conditions = await asset_base_conditions(db, ctx)
    conditions.extend(
        [
            AssetTransferLog.expected_return_date.isnot(None),
            AssetTransferLog.expected_return_date < today,
            AssetTransferLog.returned_at.is_(None),
        ]
    )
    row = (
        await db.execute(
            select(
                func.count(AssetTransferLog.id),
                func.min(AssetTransferLog.expected_return_date),
            )
            .select_from(AssetTransferLog)
            .join(Asset, Asset.id == AssetTransferLog.asset_id)
            .where(*conditions)
        )
    ).one()
    count = int(row[0] or 0)
    if count <= 0:
        return []
    oldest = row[1]
    if isinstance(oldest, datetime):
        oldest = oldest.date()
    overdue_days = (today - oldest).days if oldest else None
    detail = f"{count} 条领用/调拨记录已超过预计归还日尚未归还" + (
        f"，最长逾期 {overdue_days} 天。" if overdue_days is not None else "。"
    )
    return [
        _card(
            "overdue_returns",
            "critical",
            "逾期未归还的资产",
            detail,
            count,
            path="/asset-transfers",
        )
    ]


async def _check_approval_backlog(
    db: AsyncSession, ctx: PermissionContext, today: date
) -> list[dict]:
    now = _now()
    purchase_conditions = [PurchaseRequest.status == PurchaseRequestStatus.PENDING]
    purchase_scope = purchase_scope_condition(ctx, PurchaseRequest)
    if purchase_scope is not None:
        purchase_conditions.append(purchase_scope)
    purchase_row = (
        await db.execute(
            select(func.count(PurchaseRequest.id), func.min(PurchaseRequest.created_at)).where(
                *purchase_conditions
            )
        )
    ).one()

    disposal_conditions = await asset_base_conditions(db, ctx)
    disposal_conditions.append(AssetDisposal.status == "pending")
    disposal_row = (
        await db.execute(
            select(func.count(AssetDisposal.id), func.min(AssetDisposal.created_at))
            .select_from(AssetDisposal)
            .join(Asset, Asset.id == AssetDisposal.asset_id)
            .where(*disposal_conditions)
        )
    ).one()

    instance_conditions = [
        ApprovalInstance.status == "pending",
        ApprovalInstance.biz_type.notin_(_PENDING_BIZ_EXCLUDED),
    ]
    if not ctx.unrestricted:
        # Scoped callers only see their own pending applications.
        instance_conditions.append(ApprovalInstance.applicant_id == ctx.user_id)
    instance_row = (
        await db.execute(
            select(func.count(ApprovalInstance.id), func.min(ApprovalInstance.created_at)).where(
                *instance_conditions
            )
        )
    ).one()

    pending_purchase = int(purchase_row[0] or 0)
    pending_disposal = int(disposal_row[0] or 0)
    pending_other = int(instance_row[0] or 0)
    total = pending_purchase + pending_disposal + pending_other
    if total <= 0:
        return []

    oldest_candidates = [
        _as_utc(value) for value in (purchase_row[1], disposal_row[1], instance_row[1]) if value
    ]
    oldest = min(oldest_candidates) if oldest_candidates else None
    oldest_days = (now - oldest).days if oldest else None
    severity = "critical" if (total >= 10 or (oldest_days is not None and oldest_days >= 7)) else "warning"
    detail = (
        f"当前有 {total} 项待审批：采购申请 {pending_purchase} 条、报废申请 {pending_disposal} 条、"
        f"其他审批 {pending_other} 条"
        + (f"，等待最久的一项已 {oldest_days} 天。" if oldest_days is not None else "。")
    )
    return [
        _card(
            "pending_approval_backlog",
            severity,
            "待审批事项积压",
            detail,
            total,
            path="/approvals",
        )
    ]


async def _check_stocktake_diff(db: AsyncSession, ctx: PermissionContext, today: date) -> list[dict]:
    conditions = await asset_base_conditions(db, ctx)
    conditions.extend(
        [
            StocktakeItem.result.in_(("missing", "moved")),
            Stocktake.status.in_(("in_progress", "completed")),
        ]
    )
    row = (
        await db.execute(
            select(
                func.count(StocktakeItem.id),
                func.count(StocktakeItem.id).filter(StocktakeItem.result == "missing"),
                func.count(StocktakeItem.id).filter(StocktakeItem.result == "moved"),
            )
            .select_from(StocktakeItem)
            .join(Stocktake, Stocktake.id == StocktakeItem.stocktake_id)
            .join(Asset, Asset.id == StocktakeItem.asset_id)
            .where(*conditions)
        )
    ).one()
    count, missing, moved = int(row[0] or 0), int(row[1] or 0), int(row[2] or 0)
    if count <= 0:
        return []
    return [
        _card(
            "stocktake_diff_pending",
            "warning",
            "盘点差异待处理",
            f"盘点中发现 {count} 项差异（盘亏 {missing} 项、位置变动 {moved} 项），请复核并在盘点单中处理。",
            count,
            path="/stocktakes",
        )
    ]


async def _check_maintenance_vs_residual(
    db: AsyncSession, ctx: PermissionContext, today: date
) -> list[dict]:
    conditions = await asset_base_conditions(db, ctx)
    conditions.extend(
        [
            Asset.purchase_price.isnot(None),
            AssetMaintenanceLog.cost.isnot(None),
            Asset.status.notin_((AssetStatus.RETIRED, AssetStatus.SCRAPPED)),
        ]
    )
    residual = Asset.purchase_price * func.coalesce(Asset.salvage_rate, _DEFAULT_SALVAGE_RATE) / 100.0
    total_cost = func.sum(AssetMaintenanceLog.cost)
    grouped = (
        select(
            Asset.id.label("asset_id"),
            Asset.asset_code.label("asset_code"),
            Asset.name.label("name"),
            Asset.purchase_price.label("purchase_price"),
            Asset.salvage_rate.label("salvage_rate"),
            total_cost.label("total_cost"),
        )
        .select_from(Asset)
        .join(AssetMaintenanceLog, AssetMaintenanceLog.asset_id == Asset.id)
        .where(*conditions)
        .group_by(Asset.id, Asset.asset_code, Asset.name, Asset.purchase_price, Asset.salvage_rate)
        .having(total_cost > residual)
    )
    count = int(
        (
            await db.execute(select(func.count()).select_from(grouped.subquery()))
        ).scalar_one()
        or 0
    )
    if count <= 0:
        return []
    top_rows = (await db.execute(grouped.order_by(total_cost.desc()).limit(3))).all()
    examples: list[str] = []
    for row in top_rows:
        price = _money(row.purchase_price)
        rate = row.salvage_rate if row.salvage_rate is not None else _DEFAULT_SALVAGE_RATE
        residual_value = price * float(rate) / 100.0
        examples.append(
            f"「{row.name}」（{row.asset_code}）维保累计 {_money(row.total_cost):.2f} 元，残值约 {residual_value:.2f} 元"
        )
    detail = (
        f"有 {count} 台资产的累计维保费用已超过其残值（残值 = 原值 × 残值率，未填残值率按 5% 计），"
        + "；".join(examples)
        + "。建议评估继续维修还是进入报废处置。"
    )
    return [
        _card(
            "maintenance_cost_exceeds_residual",
            "warning",
            "维保成本高于残值",
            detail,
            count,
            path="/assets",
            query={"keyword": top_rows[0].asset_code} if top_rows else None,
        )
    ]


async def _check_duplicates(db: AsyncSession, ctx: PermissionContext, today: date) -> list[dict]:
    conditions = await asset_base_conditions(db, ctx)
    conditions.append(Asset.status.notin_((AssetStatus.RETIRED, AssetStatus.SCRAPPED)))
    model_expr = func.coalesce(Asset.model, "")
    count_expr = func.count(Asset.id)
    rows = (
        await db.execute(
            select(Asset.name, model_expr.label("model"), count_expr.label("cnt"))
            .select_from(Asset)
            .where(*conditions)
            .group_by(Asset.name, model_expr)
            .having(count_expr > 1)
            .order_by(count_expr.desc())
            .limit(200)
        )
    ).all()
    if not rows:
        return []
    groups = len(rows)
    total_assets = sum(int(row[2] or 0) for row in rows)
    top = rows[0]
    model_text = f" 型号 {top[1]}" if top[1] else ""
    detail = (
        f"发现 {groups} 组同名同型号的资产（共 {total_assets} 台），例如「{top[0]}」{model_text} 有 {int(top[2])} 台，"
        "请确认是否为重复录入。"
    )
    return [
        _card(
            "duplicate_assets",
            "info",
            "疑似重复资产",
            detail,
            groups,
            path="/assets",
            query={"keyword": top[0]},
        )
    ]


async def _check_missing_fields(db: AsyncSession, ctx: PermissionContext, today: date) -> list[dict]:
    conditions = await asset_base_conditions(db, ctx)
    conditions.append(Asset.status.notin_((AssetStatus.RETIRED, AssetStatus.SCRAPPED)))
    row = (
        await db.execute(
            select(
                func.count(Asset.id).filter(Asset.serial_number.is_(None)),
                func.count(Asset.id).filter(Asset.purchase_date.is_(None)),
                func.count(Asset.id).filter(
                    Asset.status == AssetStatus.IN_USE, Asset.assigned_to.is_(None)
                ),
            )
            .select_from(Asset)
            .where(*conditions)
        )
    ).one()
    cards: list[dict] = []
    missing_serial = int(row[0] or 0)
    if missing_serial > 0:
        cards.append(
            _card(
                "missing_serial_number",
                "info",
                "缺少序列号",
                f"{missing_serial} 台资产未登记序列号，影响保修核对与盘点。",
                missing_serial,
                path="/assets",
                query={"missing": "serialNumber"},
            )
        )
    missing_date = int(row[1] or 0)
    if missing_date > 0:
        cards.append(
            _card(
                "missing_purchase_date",
                "info",
                "缺少购入日期",
                f"{missing_date} 台资产未登记购入日期，影响折旧与账龄统计。",
                missing_date,
                path="/assets",
                query={"missing": "purchaseDate"},
            )
        )
    missing_owner = int(row[2] or 0)
    if missing_owner > 0:
        cards.append(
            _card(
                "missing_assignee",
                "info",
                "在用资产无使用人",
                f"{missing_owner} 台在用资产未指定使用人（责任人）。",
                missing_owner,
                path="/assets",
                query={"status": "in_use", "missing": "assignedTo"},
            )
        )
    return cards


_CHECKS = (
    _check_warranty,
    _check_idle,
    _check_overdue_returns,
    _check_approval_backlog,
    _check_stocktake_diff,
    _check_maintenance_vs_residual,
    _check_duplicates,
    _check_missing_fields,
)


async def build_suggestions(
    db: AsyncSession,
    ctx: PermissionContext,
    *,
    limit: int = 10,
    today: date | None = None,
) -> list[dict[str, Any]]:
    """Run every check, drop empty ones, sort by severity and cap at ``limit``."""
    reference = today or _today()
    cards: list[dict[str, Any]] = []
    for check in _CHECKS:
        try:
            cards.extend(await check(db, ctx, reference))
        except Exception:  # pragma: no cover - one unavailable table must not break all
            logger.warning("建议检查 %s 执行失败，已跳过", check.__name__, exc_info=True)
    cards.sort(
        key=lambda card: (
            SEVERITY_ORDER.get(card.get("severity", "info"), 9),
            -int(card.get("metric") or 0),
            card.get("key", ""),
        )
    )
    cap = max(1, min(int(limit or 10), 50))
    return cards[:cap]
