"""Depreciation endpoints.

Money stays in `Decimal` until the JSON boundary; `salvage_rate` is a
percentage (5 means 5 %). A purchase date in the future yields zero elapsed
time, so accumulated depreciation is never negative and the current value can
never exceed the purchase price. Errors are 404/422, never a 200 with an
`{"error": ...}` body.
"""
from __future__ import annotations

import calendar
from datetime import date, datetime, timezone
from decimal import ROUND_HALF_UP, Decimal
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import get_current_active_user, get_permission_context
from app.core.database import get_db
from app.core.rbac import PermissionContext, asset_scope_condition, ensure_asset_visible
from app.models import Asset, AssetStatus, User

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
