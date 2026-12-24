"""Stocktake (inventory count) state machine and item snapshot.

    draft -> in_progress -> completed
    draft | in_progress -> cancelled

Creating a stocktake freezes the expected state of every asset in scope
(status / department / user) into ``stocktake_items``. Checking an item only
records the observed result; completing the count stamps
``assets.last_stocktake_at`` for every item that was actually checked, so the
"not counted recently" reminder can be driven from real data. Services never
commit.
"""
from __future__ import annotations

from collections.abc import Iterable, Sequence
from datetime import datetime, timezone

from fastapi import HTTPException, status
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.rbac import department_scope_ids
from app.models.lifecycle import Stocktake, StocktakeItem
from app.models.models import Asset, Category
from app.services.audit_service import log_action
from app.services.sequences import next_value

BIZ_TYPE = "stocktakes"
CODE_PREFIX = "PD"

SCOPES: tuple[str, ...] = ("all", "department", "category")
STATUSES: tuple[str, ...] = ("draft", "in_progress", "completed", "cancelled")
RESULTS: tuple[str, ...] = ("pending", "match", "missing", "moved")
CHECK_RESULTS: tuple[str, ...] = ("match", "missing", "moved")
EDITABLE_STATUSES: tuple[str, ...] = ("draft", "in_progress")
DIFF_RESULTS: tuple[str, ...] = ("missing", "moved")

EMPTY_STATS: dict[str, int] = {"total": 0, "pending": 0, "match": 0, "missing": 0, "moved": 0}


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _status_value(value) -> str | None:
    if value is None:
        return None
    return getattr(value, "value", value)


def _require_status(stocktake: Stocktake, allowed: tuple[str, ...], detail: str) -> None:
    if stocktake.status not in allowed:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=detail)


# --------------------------------------------------------------------------- #
# Code generation
# --------------------------------------------------------------------------- #
def stocktake_code(period: str, sequence: int) -> str:
    """PD-202612-000001 — monotonic per month, never reused."""
    return f"{CODE_PREFIX}-{period}-{sequence:06d}"


async def next_stocktake_code(db: AsyncSession) -> str:
    period = datetime.now(timezone.utc).strftime("%Y%m")
    sequence = await next_value(db, f"stocktake:{period}")
    return stocktake_code(period, sequence)


# --------------------------------------------------------------------------- #
# Scope resolution
# --------------------------------------------------------------------------- #
async def category_tree_ids(db: AsyncSession, root_ids: Iterable[int]) -> list[int]:
    """Expand category ids to include every descendant (single recursive CTE)."""
    roots = [int(i) for i in root_ids]
    if not roots:
        return []
    cte = (
        select(Category.id)
        .where(Category.id.in_(roots))
        .cte(name="category_tree", recursive=True)
    )
    cte = cte.union_all(select(Category.id).join(cte, Category.parent_id == cte.c.id))
    result = await db.execute(select(cte.c.id))
    return [row[0] for row in result.all()]


async def scope_asset_conditions(
    db: AsyncSession, scope_type: str, scope_id: int | None
) -> list:
    """Filters selecting exactly the assets a stocktake covers."""
    if scope_type not in SCOPES:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="无效的盘点范围")
    conditions: list = [Asset.deleted_at.is_(None)]
    if scope_type == "all":
        return conditions

    if scope_id is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="按部门或分类盘点时必须指定范围 ID",
        )
    if scope_type == "department":
        department_ids = await department_scope_ids(db, [scope_id])
        if not department_ids:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="部门不存在")
        conditions.append(Asset.department_id.in_(department_ids))
    else:
        category_ids = await category_tree_ids(db, [scope_id])
        if not category_ids:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="分类不存在")
        conditions.append(Asset.category_id.in_(category_ids))
    return conditions


# --------------------------------------------------------------------------- #
# Items
# --------------------------------------------------------------------------- #
def make_items(rows: Sequence, stocktake_id: int | None = None) -> list[StocktakeItem]:
    """Snapshot the expected state of every asset row in scope."""
    return [
        StocktakeItem(
            stocktake_id=stocktake_id,
            asset_id=row.id,
            expected_status=_status_value(row.status),
            expected_department_id=row.department_id,
            expected_user_id=row.assigned_to,
            result="pending",
        )
        for row in rows
    ]


# --------------------------------------------------------------------------- #
# Creation and statistics
# --------------------------------------------------------------------------- #
async def create_stocktake(db: AsyncSession, *, payload, actor) -> tuple[Stocktake, int]:
    """Create a draft stocktake and immediately generate its items."""
    conditions = await scope_asset_conditions(db, payload.scope_type, payload.scope_id)
    code = await next_stocktake_code(db)

    stocktake = Stocktake(
        code=code,
        name=payload.name,
        scope_type=payload.scope_type,
        scope_id=payload.scope_id if payload.scope_type != "all" else None,
        status="draft",
        note=payload.note,
        created_by=actor.id,
    )
    db.add(stocktake)
    await db.flush()

    rows = (
        await db.execute(
            select(Asset.id, Asset.status, Asset.department_id, Asset.assigned_to)
            .where(*conditions)
            .order_by(Asset.id)
        )
    ).all()
    items = make_items(rows, stocktake.id)
    if items:
        db.add_all(items)
    await db.flush()

    await log_action(
        db,
        biz_type=BIZ_TYPE,
        biz_id=stocktake.id,
        action="CREATE",
        actor=actor,
        after={
            "code": code,
            "name": stocktake.name,
            "scope_type": stocktake.scope_type,
            "scope_id": stocktake.scope_id,
            "item_count": len(items),
        },
        summary=f"创建盘点单：{stocktake.name}（{code}，共 {len(items)} 项）",
    )
    return stocktake, len(items)


async def stats_by_stocktake(
    db: AsyncSession, stocktake_ids: Sequence[int], scope_condition=None
) -> dict[int, dict[str, int]]:
    """Result histogram per stocktake, optionally limited to the caller's scope."""
    ids = [int(i) for i in stocktake_ids]
    if not ids:
        return {}
    stats: dict[int, dict[str, int]] = {sid: dict(EMPTY_STATS) for sid in ids}

    stmt = (
        select(StocktakeItem.stocktake_id, StocktakeItem.result, func.count(StocktakeItem.id))
        .join(Asset, Asset.id == StocktakeItem.asset_id)
        .where(StocktakeItem.stocktake_id.in_(ids), Asset.deleted_at.is_(None))
        .group_by(StocktakeItem.stocktake_id, StocktakeItem.result)
    )
    if scope_condition is not None:
        stmt = stmt.where(scope_condition)

    for stocktake_id, result, count in (await db.execute(stmt)).all():
        bucket = stats.setdefault(int(stocktake_id), dict(EMPTY_STATS))
        key = result if result in ("match", "missing", "moved") else "pending"
        bucket[key] += int(count)
        bucket["total"] += int(count)
    return stats


async def stocktake_stats(db: AsyncSession, stocktake_id: int, scope_condition=None) -> dict[str, int]:
    stats = await stats_by_stocktake(db, [stocktake_id], scope_condition)
    return stats.get(stocktake_id, dict(EMPTY_STATS))


# --------------------------------------------------------------------------- #
# State machine
# --------------------------------------------------------------------------- #
async def start_stocktake(db: AsyncSession, stocktake: Stocktake, actor) -> Stocktake:
    """draft -> in_progress."""
    _require_status(stocktake, ("draft",), "只有草稿状态的盘点单可以开始")
    before = stocktake.status
    stocktake.status = "in_progress"
    stocktake.started_at = _now()
    await db.flush()

    await log_action(
        db,
        biz_type=BIZ_TYPE,
        biz_id=stocktake.id,
        action="START",
        actor=actor,
        before={"status": before},
        after={"status": stocktake.status},
        summary=f"开始盘点：{stocktake.name}（{stocktake.code}）",
    )
    return stocktake


def _provided_fields(payload) -> set[str] | None:
    """Field names the caller explicitly sent, or ``None`` for non-pydantic payloads.

    With a pydantic payload an explicitly sent ``null`` means "clear this field",
    while an omitted field means "leave it untouched". Plain objects (tests,
    internal callers) keep the historical "only non-None values are written".
    """
    fields_set = getattr(payload, "model_fields_set", None)
    return fields_set if isinstance(fields_set, set) else None


async def update_item(
    db: AsyncSession,
    *,
    stocktake: Stocktake,
    item: StocktakeItem,
    payload,
    actor,
    asset=None,
) -> StocktakeItem:
    """Record the observed result of one item (draft / in_progress only)."""
    if stocktake.status not in EDITABLE_STATUSES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="盘点单已完成或已取消，不能再修改盘点明细",
        )
    if payload.result not in CHECK_RESULTS:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="无效的盘点结果")

    before = {
        "result": item.result,
        "actual_status": item.actual_status,
        "actual_department_id": item.actual_department_id,
        "actual_user_id": item.actual_user_id,
        "note": item.note,
        "checked_by": item.checked_by,
        "checked_at": item.checked_at.isoformat() if item.checked_at else None,
    }

    provided = _provided_fields(payload)

    def _write(field: str, value) -> bool:
        if provided is None:
            return value is not None
        return field in provided

    item.result = payload.result
    if _write("actual_status", payload.actual_status):
        item.actual_status = payload.actual_status
    if _write("actual_department_id", payload.actual_department_id):
        item.actual_department_id = payload.actual_department_id
    if _write("actual_user_id", payload.actual_user_id):
        item.actual_user_id = payload.actual_user_id
    if _write("note", payload.note):
        item.note = payload.note
    item.checked_by = actor.id
    item.checked_at = _now()
    await db.flush()

    await log_action(
        db,
        biz_type=BIZ_TYPE,
        biz_id=stocktake.id,
        action="ITEM_CHECK",
        actor=actor,
        before=before,
        after={
            "item_id": item.id,
            "asset_id": item.asset_id,
            "result": item.result,
            "actual_status": item.actual_status,
            "actual_department_id": item.actual_department_id,
            "actual_user_id": item.actual_user_id,
            "note": item.note,
        },
        asset_code=getattr(asset, "asset_code", None),
        summary=(
            f"盘点登记：{stocktake.code} / {getattr(asset, 'name', item.asset_id)}"
            f" → {item.result}"
        ),
    )
    return item


async def complete_stocktake(db: AsyncSession, stocktake: Stocktake, actor) -> dict[str, int]:
    """in_progress -> completed; stamps `last_stocktake_at` on checked assets."""
    _require_status(stocktake, ("in_progress",), "只有进行中的盘点单可以完成")
    now = _now()
    stats = await stocktake_stats(db, stocktake.id)

    checked_asset_ids = (
        await db.execute(
            select(StocktakeItem.asset_id).where(
                StocktakeItem.stocktake_id == stocktake.id,
                StocktakeItem.result != "pending",
            )
        )
    ).scalars().all()
    if checked_asset_ids:
        await db.execute(
            update(Asset)
            .where(Asset.id.in_(list(checked_asset_ids)))
            .values(last_stocktake_at=now)
        )

    before = stocktake.status
    stocktake.status = "completed"
    stocktake.completed_at = now
    await db.flush()

    await log_action(
        db,
        biz_type=BIZ_TYPE,
        biz_id=stocktake.id,
        action="COMPLETE",
        actor=actor,
        before={"status": before},
        after={"status": stocktake.status, **stats},
        summary=(
            f"完成盘点：{stocktake.name}（{stocktake.code}），共 {stats['total']} 项，"
            f"相符 {stats['match']} 项，盘亏 {stats['missing']} 项，位置不符 {stats['moved']} 项"
        ),
    )
    if stats["missing"] or stats["moved"]:
        await log_action(
            db,
            biz_type=BIZ_TYPE,
            biz_id=stocktake.id,
            action="DIFF",
            actor=actor,
            after={
                "missing": stats["missing"],
                "moved": stats["moved"],
                "match": stats["match"],
                "pending": stats["pending"],
            },
            summary=(
                f"盘点差异：{stocktake.code} 盘亏 {stats['missing']} 项、"
                f"位置/使用人不符 {stats['moved']} 项"
            ),
        )
    return stats


async def cancel_stocktake(db: AsyncSession, stocktake: Stocktake, actor) -> Stocktake:
    """draft | in_progress -> cancelled."""
    _require_status(stocktake, EDITABLE_STATUSES, "只有草稿或进行中的盘点单可以取消")
    before = stocktake.status
    stocktake.status = "cancelled"
    await db.flush()

    await log_action(
        db,
        biz_type=BIZ_TYPE,
        biz_id=stocktake.id,
        action="CANCEL",
        actor=actor,
        before={"status": before},
        after={"status": stocktake.status},
        summary=f"取消盘点：{stocktake.name}（{stocktake.code}）",
    )
    return stocktake
