"""Depreciation endpoints.

Money stays in `Decimal` until the JSON boundary; `salvage_rate` is a
percentage (5 means 5 %). A purchase date in the future yields zero elapsed
time, so accumulated depreciation is never negative and the current value can
never exceed the purchase price. Errors are 404/422, never a 200 with an
`{"error": ...}` body.
"""
from __future__ import annotations

import calendar
import csv
import io
import re
from datetime import date, datetime, timezone
from decimal import ROUND_HALF_UP, Decimal
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import get_current_active_user, get_permission_context
from app.core.database import get_db
from app.core.rbac import PermissionContext, asset_scope_condition, ensure_asset_visible
from app.models import Asset, AssetStatus, DepreciationSnapshot, User
from app.schemas.schemas import DepreciationSnapshotRequest
from app.services.audit_service import log_action

router = APIRouter(prefix="/depreciation", tags=["资产折旧"])

DEFAULT_DEPRECIATION_YEARS = 5
# `assets.salvage_rate` is a percentage: 5 means 5 %.
DEFAULT_SALVAGE_RATE = Decimal("5")
_ACTIVE_STATUSES = (AssetStatus.IN_USE, AssetStatus.IDLE)
_CENT = Decimal("0.01")
_HUNDRED = Decimal("100")


# --------------------------------------------------------------------------- #
# Calculation helpers (pure, side-effect free)
# --------------------------------------------------------------------------- #
def _as_date(value: date | datetime | None) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    return value


def _to_decimal(value: object) -> Decimal:
    """Decimal columns arrive as `Decimal`; never route money through a float."""
    if isinstance(value, Decimal):
        return value
    return Decimal(str(value))


def _money(value: Decimal) -> float:
    return float(Decimal(value).quantize(_CENT, rounding=ROUND_HALF_UP))


def _normalise_rate(value: object) -> Decimal:
    """Salvage rate as a percentage clamped to 0..100."""
    try:
        rate = _to_decimal(value) if value is not None else DEFAULT_SALVAGE_RATE
    except (TypeError, ValueError, ArithmeticError):
        rate = DEFAULT_SALVAGE_RATE
    return min(max(rate, Decimal("0")), _HUNDRED)


def _add_months(start: date, months: int) -> date:
    month_index = start.month - 1 + months
    year = start.year + month_index // 12
    month = month_index % 12 + 1
    day = min(start.day, calendar.monthrange(year, month)[1])
    return date(year, month, day)


def elapsed_months(purchase_date: date, as_of: date) -> Decimal:
    """Elapsed months, prorated for the partially elapsed month.

    A purchase date on or after `as_of` returns 0, which keeps every derived
    amount in the valid range.
    """
    if purchase_date is None or as_of <= purchase_date:
        return Decimal("0")
    months = (as_of.year - purchase_date.year) * 12 + (as_of.month - purchase_date.month)
    if as_of.day < purchase_date.day:
        months -= 1
    months = max(months, 0)
    anniversary = _add_months(purchase_date, months)
    next_anniversary = _add_months(purchase_date, months + 1)
    span = (next_anniversary - anniversary).days
    partial_days = max((as_of - anniversary).days, 0)
    partial = Decimal(partial_days) / Decimal(span) if span else Decimal("0")
    return Decimal(months) + partial


def _depreciation_metrics(
    purchase_price: Decimal | None,
    purchase_date: date | None,
    as_of: date,
    years: int,
    method: str,
    salvage_rate: Decimal | None,
) -> dict:
    """Core calculation; every amount is a `Decimal`."""
    price = _to_decimal(purchase_price) if purchase_price is not None else Decimal("0")
    years = years if years and years > 0 else DEFAULT_DEPRECIATION_YEARS
    rate_pct = _normalise_rate(salvage_rate)

    if price <= 0:
        return {
            "original": price,
            "salvage": Decimal("0"),
            "accumulated": Decimal("0"),
            "current": price,
            "years_used": Decimal("0"),
            "annual": None,
        }

    salvage_value = price * rate_pct / _HUNDRED
    depreciable = max(price - salvage_value, Decimal("0"))
    years_used = elapsed_months(purchase_date, as_of) / Decimal("12")

    if method == "declining-balance":
        rate = Decimal("2") / Decimal(years)  # 双倍余额递减率（按整年）
        book_value = price
        accumulated = Decimal("0")
        full_years = int(years_used)
        fraction = years_used - Decimal(full_years)

        # Completed years are charged in full ...
        for _ in range(min(full_years, years)):
            charge = min(book_value * rate, book_value - salvage_value)
            if charge <= 0:
                break
            accumulated += charge
            book_value -= charge
        # ... the elapsed part of the current year only proportionally, so the
        # first year is never charged up front.
        if full_years < years and fraction > 0 and book_value > salvage_value:
            charge = min(book_value * rate * fraction, book_value - salvage_value)
            if charge > 0:
                accumulated += charge
                book_value -= charge
        current_value = max(book_value, salvage_value)
        annual = None
    else:
        annual = depreciable / Decimal(years)
        accumulated = min(annual * years_used, depreciable)
        current_value = max(price - accumulated, salvage_value)

    return {
        "original": price,
        "salvage": salvage_value,
        "accumulated": accumulated,
        "current": current_value,
        "years_used": years_used,
        "annual": annual,
    }


def _format_metrics(metrics: dict, years: int) -> dict:
    """Decimal metrics -> JSON numbers (rounded once, at the boundary)."""
    original = metrics["original"]
    accumulated = metrics["accumulated"]
    current = metrics["current"]
    years_used = metrics["years_used"]
    years = years if years and years > 0 else DEFAULT_DEPRECIATION_YEARS

    result = {
        "originalValue": _money(original),
        "currentValue": _money(current),
        "accumulatedDepreciation": _money(accumulated),
        "depreciationRate": _money(accumulated / original * _HUNDRED) if original > 0 else 0.0,
        "usedYears": float(round(years_used, 2)),
        "netValueRate": _money(current / original * _HUNDRED) if original > 0 else 0.0,
        "salvageValue": _money(metrics["salvage"]),
        "remainingYears": float(round(max(Decimal(years) - years_used, Decimal("0")), 2)),
    }
    if metrics.get("annual") is not None:
        result["annualDepreciation"] = _money(metrics["annual"])
    return result


def calculate_straight_line(
    purchase_price: Decimal | float | None,
    purchase_date: date | None,
    now: date,
    years: int,
    salvage_rate: Decimal | float | None,
) -> dict:
    """直线法折旧（按已使用月份分摊）"""
    metrics = _depreciation_metrics(
        purchase_price, purchase_date, now, years, "straight-line", salvage_rate
    )
    return _format_metrics(metrics, years)


def calculate_declining_balance(
    purchase_price: Decimal | float | None,
    purchase_date: date | None,
    now: date,
    years: int,
    salvage_rate: Decimal | float | None,
) -> dict:
    """双倍余额递减法折旧（首个年度按实际经过时间分摊）"""
    metrics = _depreciation_metrics(
        purchase_price, purchase_date, now, years, "declining-balance", salvage_rate
    )
    return _format_metrics(metrics, years)


def _resolve_years(value: int | None) -> int:
    return value if value and value > 0 else DEFAULT_DEPRECIATION_YEARS


def _resolve_method(value: str | None) -> str:
    return value if value in ("straight-line", "declining-balance") else "straight-line"


# --------------------------------------------------------------------------- #
# Monthly snapshots (v3.1)
# --------------------------------------------------------------------------- #
_PERIOD_RE = re.compile(r"^(\d{4})-(0[1-9]|1[0-2])$")
_SNAPSHOT_CSV_HEADER = [
    "期间", "资产编号", "资产名称", "购入原值", "累计折旧",
    "账面价值", "折旧方法", "折旧年限", "残值率(%)", "生成时间",
]


def period_end(period: str) -> date:
    """Validate `YYYY-MM` (422 otherwise) and return the last day of that month."""
    matched = _PERIOD_RE.match(period or "")
    if matched is None:
        raise HTTPException(status_code=422, detail="期间格式应为 YYYY-MM")
    year, month = int(matched.group(1)), int(matched.group(2))
    return date(year, month, calendar.monthrange(year, month)[1])


def _quantize(value: Decimal) -> Decimal:
    return Decimal(value).quantize(_CENT, rounding=ROUND_HALF_UP)


def build_snapshot_values(asset: Asset, as_of: date) -> dict:
    """Frozen amounts for one asset at `as_of`, using the shared algorithm."""
    years = _resolve_years(asset.depreciation_years)
    method = _resolve_method(asset.depreciation_method)
    salvage = _normalise_rate(asset.salvage_rate)
    metrics = _depreciation_metrics(
        asset.purchase_price, _as_date(asset.purchase_date), as_of, years, method, salvage
    )
    return {
        "purchase_price": _quantize(metrics["original"]),
        "accumulated": _quantize(metrics["accumulated"]),
        "book_value": _quantize(metrics["current"]),
        "method": method,
        "years": years,
        "salvage_rate": _quantize(salvage),
    }


def _snapshot_item(snapshot: DepreciationSnapshot, asset_name: str, asset_code: str) -> dict:
    return {
        "id": snapshot.id,
        "assetId": snapshot.asset_id,
        "assetCode": asset_code,
        "assetName": asset_name,
        "period": snapshot.period,
        "purchasePrice": (
            _money(snapshot.purchase_price) if snapshot.purchase_price is not None else None
        ),
        "accumulated": _money(snapshot.accumulated or Decimal("0")),
        "bookValue": _money(snapshot.book_value or Decimal("0")),
        "method": snapshot.method,
        "years": snapshot.years,
        "salvageRate": (
            _money(snapshot.salvage_rate) if snapshot.salvage_rate is not None else None
        ),
        "computedAt": snapshot.computed_at.isoformat() if snapshot.computed_at else None,
    }


# --------------------------------------------------------------------------- #
# Endpoints
# --------------------------------------------------------------------------- #
@router.get("/asset/{asset_id}")
async def calculate_asset_depreciation(
    asset_id: int,
    as_of_date: Optional[date] = Query(None, description="计算日期 YYYY-MM-DD"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
    ctx: PermissionContext = Depends(get_permission_context),
):
    """计算单个资产的折旧"""
    asset = await db.scalar(select(Asset).where(Asset.id == asset_id))
    if asset is None:
        raise HTTPException(status_code=404, detail="资产不存在")
    await ensure_asset_visible(db, ctx, asset)

    # FastAPI parses the query parameter as a date, so a malformed value is a 422.
    as_of = as_of_date or datetime.now(timezone.utc).date()
    purchase_date = _as_date(asset.purchase_date)
    if purchase_date is None:
        raise HTTPException(status_code=422, detail="该资产缺少购买日期，无法计算折旧")
    if asset.purchase_price is None or _to_decimal(asset.purchase_price) <= 0:
        raise HTTPException(status_code=422, detail="该资产缺少购买价格，无法计算折旧")

    years = _resolve_years(asset.depreciation_years)
    method = _resolve_method(asset.depreciation_method)
    salvage = _normalise_rate(asset.salvage_rate)

    metrics = _depreciation_metrics(
        asset.purchase_price, purchase_date, as_of, years, method, salvage
    )
    calc_result = _format_metrics(metrics, years)

    return {
        "assetId": asset.id,
        "assetName": asset.name,
        "assetCode": asset.asset_code,
        "purchaseDate": purchase_date.isoformat(),
        "asOfDate": as_of.isoformat(),
        "method": method,
        "depreciationYears": years,
        "salvageRate": _money(salvage),
        **calc_result,
    }


@router.get("/list")
async def list_depreciation(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    keyword: Optional[str] = None,
    as_of_date: Optional[date] = Query(None, description="计算日期 YYYY-MM-DD"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
    ctx: PermissionContext = Depends(get_permission_context),
):
    """批量计算资产折旧（汇总覆盖整个筛选结果，而不是当前页）"""
    as_of = as_of_date or datetime.now(timezone.utc).date()

    conditions = [
        Asset.purchase_price.isnot(None),
        Asset.purchase_price > 0,
        Asset.purchase_date.isnot(None),
        Asset.status.in_(_ACTIVE_STATUSES),
    ]
    scope = await asset_scope_condition(db, ctx)
    if scope is not None:
        conditions.append(scope)
    if keyword:
        pattern = f"%{keyword}%"
        conditions.append(or_(Asset.name.ilike(pattern), Asset.asset_code.ilike(pattern)))

    rows = (
        await db.execute(
            select(
                Asset.id,
                Asset.name,
                Asset.asset_code,
                Asset.purchase_date,
                Asset.purchase_price,
                Asset.depreciation_years,
                Asset.depreciation_method,
                Asset.salvage_rate,
            )
            .where(*conditions)
            .order_by(Asset.id)
        )
    ).all()

    total = len(rows)
    total_original = Decimal("0")
    total_current = Decimal("0")
    total_accumulated = Decimal("0")
    computed: list[tuple[object, dict, int]] = []

    for row in rows:
        years = _resolve_years(row.depreciation_years)
        method = _resolve_method(row.depreciation_method)
        metrics = _depreciation_metrics(
            row.purchase_price,
            _as_date(row.purchase_date),
            as_of,
            years,
            method,
            row.salvage_rate,
        )
        total_original += metrics["original"]
        total_current += metrics["current"]
        total_accumulated += metrics["accumulated"]
        computed.append((row, metrics, years))

    offset = (page - 1) * page_size
    items = []
    for row, metrics, years in computed[offset : offset + page_size]:
        purchase_date = _as_date(row.purchase_date)
        items.append(
            {
                "assetId": row.id,
                "assetName": row.name,
                "assetCode": row.asset_code,
                "purchaseDate": purchase_date.isoformat() if purchase_date else None,
                "asOfDate": as_of.isoformat(),
                "method": _resolve_method(row.depreciation_method),
                "depreciationYears": years,
                "salvageRate": _money(_normalise_rate(row.salvage_rate)),
                **_format_metrics(metrics, years),
            }
        )

    return {
        "items": items,
        "total": total,
        "summary": {
            "totalOriginalValue": _money(total_original),
            "totalCurrentValue": _money(total_current),
            "totalAccumulatedDepreciation": _money(total_accumulated),
            "totalDepreciationRate": (
                _money(total_accumulated / total_original * _HUNDRED)
                if total_original > 0
                else 0.0
            ),
        },
    }


@router.post("/snapshots")
async def create_depreciation_snapshots(
    payload: DepreciationSnapshotRequest,
    db: AsyncSession = Depends(get_db),
    actor: User = Depends(get_current_active_user),
    ctx: PermissionContext = Depends(get_permission_context),
) -> dict:
    """冻结某一期间的折旧结果。

    计算日 = 该期间最后一天；范围 = 未软删、status ∈ (in_use, idle)、有购入价的资产
    （并限定在调用者的资产数据范围内）。同一资产+期间重复生成会覆盖（幂等）。
    """
    as_of = period_end(payload.period)

    conditions = [Asset.purchase_price.isnot(None), Asset.status.in_(_ACTIVE_STATUSES)]
    scope = await asset_scope_condition(db, ctx)
    if scope is not None:
        conditions.append(scope)
    assets = (
        await db.execute(select(Asset).where(*conditions).order_by(Asset.id))
    ).scalars().all()

    existing = {
        row.asset_id: row
        for row in (
            await db.execute(
                select(DepreciationSnapshot).where(DepreciationSnapshot.period == payload.period)
            )
        ).scalars().all()
    }

    now = datetime.now(timezone.utc)
    total_book_value = Decimal("0")
    for asset in assets:
        values = build_snapshot_values(asset, as_of)
        total_book_value += values["book_value"]
        snapshot = existing.get(asset.id)
        if snapshot is None:
            snapshot = DepreciationSnapshot(asset_id=asset.id, period=payload.period)
            db.add(snapshot)
        snapshot.purchase_price = values["purchase_price"]
        snapshot.accumulated = values["accumulated"]
        snapshot.book_value = values["book_value"]
        snapshot.method = values["method"]
        snapshot.years = values["years"]
        snapshot.salvage_rate = values["salvage_rate"]
        snapshot.computed_at = now
    await db.flush()

    await log_action(
        db,
        biz_type="depreciation_snapshots",
        biz_id=None,
        action="GENERATE",
        actor=actor,
        after={
            "period": payload.period,
            "count": len(assets),
            "total_book_value": str(_quantize(total_book_value)),
        },
        summary=(
            f"生成 {payload.period} 折旧快照：{len(assets)} 条，"
            f"账面价值合计 {_money(total_book_value):.2f}"
        ),
    )
    await db.commit()
    return {
        "period": payload.period,
        "count": len(assets),
        "totalBookValue": _money(total_book_value),
    }


@router.get("/snapshots/export")
async def export_depreciation_snapshots(
    period: Optional[str] = Query(None, description="期间 YYYY-MM；不传则导出全部期间"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
    ctx: PermissionContext = Depends(get_permission_context),
) -> StreamingResponse:
    """导出折旧快照 CSV（UTF-8 BOM，Excel 可直接打开）。"""
    conditions = []
    if period:
        period_end(period)
        conditions.append(DepreciationSnapshot.period == period)
    scope = await asset_scope_condition(db, ctx)
    if scope is not None:
        conditions.append(scope)

    rows = (
        await db.execute(
            select(DepreciationSnapshot, Asset.name, Asset.asset_code)
            .join(Asset, Asset.id == DepreciationSnapshot.asset_id)
            .where(*conditions)
            .order_by(
                DepreciationSnapshot.period.desc(), DepreciationSnapshot.asset_id
            )
        )
    ).all()

    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(_SNAPSHOT_CSV_HEADER)
    for snapshot, asset_name, asset_code in rows:
        writer.writerow([
            snapshot.period,
            asset_code,
            asset_name,
            f"{_quantize(snapshot.purchase_price):.2f}" if snapshot.purchase_price is not None else "",
            f"{_quantize(snapshot.accumulated or Decimal('0')):.2f}",
            f"{_quantize(snapshot.book_value or Decimal('0')):.2f}",
            snapshot.method or "",
            snapshot.years or "",
            f"{_quantize(snapshot.salvage_rate):.2f}" if snapshot.salvage_rate is not None else "",
            snapshot.computed_at.isoformat() if snapshot.computed_at else "",
        ])

    filename = f"depreciation_snapshots_{period or 'all'}.csv"
    return StreamingResponse(
        iter(["\ufeff" + buffer.getvalue()]),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/snapshots")
async def list_depreciation_snapshots(
    period: Optional[str] = Query(None, description="期间 YYYY-MM；不传则返回全部期间"),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
    ctx: PermissionContext = Depends(get_permission_context),
) -> dict:
    """分页查看折旧快照（附带资产名称/编码，遵守资产数据范围）。"""
    conditions = []
    if period:
        period_end(period)
        conditions.append(DepreciationSnapshot.period == period)
    scope = await asset_scope_condition(db, ctx)
    if scope is not None:
        conditions.append(scope)

    total = int(
        await db.scalar(
            select(func.count(DepreciationSnapshot.id))
            .join(Asset, Asset.id == DepreciationSnapshot.asset_id)
            .where(*conditions)
        )
        or 0
    )
    rows = (
        await db.execute(
            select(DepreciationSnapshot, Asset.name, Asset.asset_code)
            .join(Asset, Asset.id == DepreciationSnapshot.asset_id)
            .where(*conditions)
            .order_by(DepreciationSnapshot.period.desc(), DepreciationSnapshot.asset_id)
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    ).all()

    return {
        "total": total,
        "items": [
            _snapshot_item(snapshot, asset_name, asset_code)
            for snapshot, asset_name, asset_code in rows
        ],
    }
