"""Semantic layer: metric/dimension registry + parameterised, scoped queries.

Every query function has the signature::

    async def query_x(db, ctx, params, limit) -> SemanticResult

and:

* is hand-written SQLAlchemy (no text-to-SQL, no dynamic SQL fragments from
  user input);
* calls :func:`asset_scope_condition` / :func:`purchase_scope_condition` so a
  department-scoped caller only ever aggregates over their own assets;
* never returns more than ``limit`` rows (the caller passes
  ``settings.AI_MAX_ROWS`` or the configured override) and reports the true
  total separately so ``truncated`` can be derived;
* emits camelCase keys for columns and rows (``{"key": "assetCode"}`` matches
  ``rows[0]["assetCode"]``) because the frontend rewrites snake_case keys.

``METRICS`` / ``DIMENSIONS`` are the registry documentation of what the layer
can compute; ``QUERIES`` is the intent -> function dispatch table used by
:func:`run_query`.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from typing import Any, Awaitable, Callable

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.rbac import (
    PermissionContext,
    asset_scope_condition,
    purchase_scope_condition,
)
from app.models import (
    Asset,
    AssetDisposal,
    AssetMaintenanceLog,
    AssetStatus,
    AssetTransferLog,
    AuditLog,
    Category,
    Department,
    DepreciationSnapshot,
    PurchaseRequest,
    PurchaseRequestStatus,
    Stocktake,
    StocktakeItem,
    Supplier,
    User,
)
from app.services.ai.intent import STATUS_LABELS

logger = logging.getLogger(__name__)

# --------------------------------------------------------------------------- #
# Registry (documentation + LLM catalog)
# --------------------------------------------------------------------------- #
METRICS: dict[str, str] = {
    "assetCount": "资产数量（未删除且在调用方数据范围内）",
    "assetOriginalValue": "资产原值合计（购入价格之和）",
    "assetBookValue": "资产账面净值合计（每台资产最近一期折旧快照）",
    "idleAssetCount": "闲置资产数量",
    "warrantyExpiringCount": "即将过保资产数量",
    "maintenanceDueCount": "待维保记录数量",
    "purchaseRequestCount": "采购申请数量",
    "purchaseAmount": "采购金额合计（已采购取实际价，其余取预估价）",
    "overdueReturnCount": "逾期未归还记录数",
    "stocktakeDiffCount": "盘点差异项数",
    "pendingDisposalCount": "待审批报废申请数",
    "supplierPurchaseAmount": "供应商采购金额",
    "changeLogCount": "变更/操作记录数",
}

DIMENSIONS: dict[str, str] = {
    "department": "部门（Asset.department_id，未分配归入「未分配部门」）",
    "category": "资产分类（Asset.category_id）",
    "status": "资产状态枚举：in_use/idle/maintenance/retired/scrapped",
    "supplier": "供应商（采购申请与资产）",
    "user": "使用人（Asset.assigned_to）",
    "timeWindow": "时间窗（今天/本周/本月/近N天/今年/具体起止日期，按 UTC 自然日）",
}

BIZ_TYPE_LABELS: dict[str, str] = {
    "assets": "资产",
    "asset_maintenance": "维保记录",
    "asset_transfers": "资产转移",
    "asset_disposals": "报废处置",
    "stocktakes": "盘点",
    "purchase_requests": "采购申请",
    "categories": "分类",
    "suppliers": "供应商",
    "departments": "部门",
    "settings": "系统设置",
    "users": "用户",
    "auth": "登录认证",
    "approval_flows": "审批流程",
    "approval_instances": "审批",
    "depreciation_snapshots": "折旧快照",
    "ai": "智能助手",
}
ACTION_LABELS: dict[str, str] = {
    "CREATE": "新增",
    "UPDATE": "更新",
    "DELETE": "删除",
    "IMPORT": "导入",
    "APPROVE": "批准",
    "REJECT": "驳回",
    "TRANSFER": "转移",
    "BATCH_DELETE": "批量删除",
    "BATCH_TRANSFER": "批量转移",
    "ASK": "提问",
    "LOGIN": "登录",
    "LOGOUT": "登出",
}
PURCHASE_STATUS_LABELS: dict[str, str] = {
    PurchaseRequestStatus.DRAFT.value: "草稿",
    PurchaseRequestStatus.PENDING.value: "待审批",
    PurchaseRequestStatus.APPROVED.value: "已批准",
    PurchaseRequestStatus.REJECTED.value: "已驳回",
    PurchaseRequestStatus.PURCHASED.value: "已采购",
}
TRANSFER_TYPE_LABELS: dict[str, str] = {"assign": "领用", "transfer": "调拨", "revoke": "收回"}
STOCKTAKE_STATUS_LABELS: dict[str, str] = {
    "draft": "草稿",
    "in_progress": "进行中",
    "completed": "已完成",
    "cancelled": "已取消",
}
STOCKTAKE_RESULT_LABELS: dict[str, str] = {
    "pending": "待盘点",
    "match": "一致",
    "missing": "盘亏",
    "moved": "位置变动",
}

_ACTIVE_STATUSES = (AssetStatus.IN_USE, AssetStatus.IDLE)


@dataclass
class SemanticResult:
    columns: list[dict[str, str]] = field(default_factory=list)
    rows: list[dict[str, Any]] = field(default_factory=list)
    total: int = 0
    metrics: list[dict[str, Any]] = field(default_factory=list)
    explanation: str = ""
    answer: str = ""


# --------------------------------------------------------------------------- #
# Small value helpers
# --------------------------------------------------------------------------- #
def _today() -> date:
    return datetime.now(timezone.utc).date()


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _as_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)


def _as_date(value: date | datetime | None) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    return value


def _iso(value: date | datetime | None) -> str | None:
    if value is None:
        return None
    return value.isoformat()


def _money(value: Any) -> float:
    if value is None:
        return 0.0
    if not isinstance(value, Decimal):
        try:
            value = Decimal(str(value))
        except Exception:
            return 0.0
    return float(round(value, 2))


def _plain_money(value: Any) -> float | None:
    if value is None:
        return None
    return _money(value)


def _status_code(status: Any) -> str:
    return status.value if hasattr(status, "value") else str(status)


def status_label(status: Any) -> str:
    code = _status_code(status) if status is not None else ""
    return STATUS_LABELS.get(code, code or "未知")


def _label(mapping: dict[str, str], code: Any) -> str:
    key = _status_code(code) if code is not None else ""
    return mapping.get(key, key or "未知")


def _parse_date(value: Any) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str) and value.strip():
        try:
            return date.fromisoformat(value.strip()[:10])
        except ValueError:
            return None
    return None


def row_limit(max_rows: int | None = None) -> int:
    """Hard row cap for a single answer (defaults to ``settings.AI_MAX_ROWS``)."""
    try:
        raw = int(max_rows if max_rows is not None else settings.AI_MAX_ROWS)
    except (TypeError, ValueError):
        raw = 200
    return max(1, min(raw, 5000))


async def _aggregate(db: AsyncSession, stmt) -> tuple:
    row = (await db.execute(stmt)).one()
    return tuple(row)


# --------------------------------------------------------------------------- #
# Scope / dimension helpers
# --------------------------------------------------------------------------- #
async def asset_base_conditions(db: AsyncSession, ctx: PermissionContext) -> list:
    """Conditions shared by every asset query (soft delete + caller data scope)."""
    conditions = [Asset.deleted_at.is_(None)]
    scope = await asset_scope_condition(db, ctx)
    if scope is not None:
        conditions.append(scope)
    return conditions


def asset_joins(stmt):
    """LEFT JOIN category/department so dimension filters and labels work."""
    return (
        stmt.select_from(Asset)
        .outerjoin(Category, Category.id == Asset.category_id)
        .outerjoin(Department, Department.id == Asset.department_id)
    )


def apply_dimension_filters(conditions: list, params: dict, *, use_status: bool = True) -> None:
    """Append the optional departmentName / categoryName / status filters."""
    params = params or {}
    department_name = params.get("departmentName")
    if isinstance(department_name, str) and department_name.strip():
        conditions.append(Department.name == department_name.strip())
    category_name = params.get("categoryName")
    if isinstance(category_name, str) and category_name.strip():
        conditions.append(Category.name == category_name.strip())
    if use_status:
        status = params.get("status")
        if isinstance(status, str):
            try:
                conditions.append(Asset.status == AssetStatus(status.strip()))
            except ValueError:
                logger.info("忽略未知的资产状态筛选：%s", status)


def _window_datetimes(
    params: dict, *, default_days: int | None = None
) -> tuple[datetime | None, datetime | None]:
    """Return ``(start, end_exclusive)`` UTC bounds from window params."""
    params = params or {}
    today = _today()
    start_day = _parse_date(params.get("startDate"))
    end_day = _parse_date(params.get("endDate"))
    if start_day is None and end_day is None:
        days: int | None = None
        try:
            raw_days = params.get("days")
            if raw_days:
                days = max(1, min(int(raw_days), 3650))
        except (TypeError, ValueError):
            days = None
        if days:
            end_day = today
            start_day = today - timedelta(days=days - 1)
        elif default_days:
            end_day = today
            start_day = today - timedelta(days=default_days - 1)
    start = (
        datetime.combine(start_day, time.min, tzinfo=timezone.utc) if start_day else None
    )
    end = (
        datetime.combine(end_day + timedelta(days=1), time.min, tzinfo=timezone.utc)
        if end_day
        else None
    )
    return start, end


def _as_int(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.strip().lstrip("-").isdigit():
        return int(value.strip())
    return None


def _clamp_days(value: Any, default: int) -> int:
    parsed = _as_int(value)
    if parsed is None:
        parsed = default
    return max(1, min(parsed, 365))


async def load_vocabulary(db: AsyncSession) -> dict[str, list[str]]:
    """Department/category names used by the intent parser (no scope, names only)."""
    departments = [row[0] for row in (await db.execute(select(Department.name))).all() if row[0]]
    categories = [row[0] for row in (await db.execute(select(Category.name))).all() if row[0]]
    return {"departments": departments, "categories": categories}


# --------------------------------------------------------------------------- #
# Column definitions (camelCase keys shared with row dicts)
# --------------------------------------------------------------------------- #
def _cols(*pairs: tuple[str, str]) -> list[dict[str, str]]:
    return [{"key": key, "label": label} for key, label in pairs]


_ASSET_LIST_COLUMNS = _cols(
    ("assetCode", "资产编号"),
    ("name", "名称"),
    ("categoryName", "分类"),
    ("departmentName", "部门"),
    ("statusLabel", "状态"),
    ("warrantyExpireDate", "保修期至"),
    ("daysRemaining", "剩余天数"),
    ("purchasePrice", "购入价格"),
)


# --------------------------------------------------------------------------- #
# 1) warranty_expiring
# --------------------------------------------------------------------------- #
async def query_warranty_expiring(
    db: AsyncSession, ctx: PermissionContext, params: dict, limit: int
) -> SemanticResult:
    today = _today()
    days = _clamp_days((params or {}).get("days"), 30)
    expired_only = bool((params or {}).get("expiredOnly"))

    conditions = await asset_base_conditions(db, ctx)
    apply_dimension_filters(conditions, params, use_status=False)
    conditions.extend(
        [
            Asset.warranty_expire_date.isnot(None),
            Asset.status.in_(_ACTIVE_STATUSES),
        ]
    )
    if expired_only:
        conditions.append(Asset.warranty_expire_date < today)
        conditions.append(Asset.warranty_expire_date >= today - timedelta(days=365))
        scope_label = "近一年内已过保"
    else:
        conditions.append(Asset.warranty_expire_date >= today)
        conditions.append(Asset.warranty_expire_date <= today + timedelta(days=days))
        scope_label = f"未来 {days} 天内过保"

    total, total_value = await _aggregate(
        db,
        select(
            func.count(Asset.id),
            func.coalesce(func.sum(Asset.purchase_price), 0),
        )
        .select_from(Asset)
        .outerjoin(Category, Category.id == Asset.category_id)
        .outerjoin(Department, Department.id == Asset.department_id)
        .where(*conditions),
    )
    stmt = asset_joins(select(Asset, Category.name, Department.name)).where(*conditions)
    stmt = stmt.order_by(Asset.warranty_expire_date.asc(), Asset.id.asc()).limit(limit)
    rows = (await db.execute(stmt)).all()

    out_rows: list[dict[str, Any]] = []
    for row in rows:
        asset = row[0]
        expire = _as_date(asset.warranty_expire_date)
        out_rows.append(
            {
                "assetCode": asset.asset_code,
                "name": asset.name,
                "categoryName": row[1],
                "departmentName": row[2],
                "statusLabel": status_label(asset.status),
                "warrantyExpireDate": _iso(expire),
                "daysRemaining": (expire - today).days if expire else None,
                "purchasePrice": _money(asset.purchase_price),
            }
        )

    total = int(total or 0)
    if out_rows:
        first = out_rows[0]
        answer = (
            f"{scope_label}的资产共 {total} 台，原值合计 {_money(total_value):.2f} 元；"
            f"最近到期的是「{first['name']}」（{first['assetCode']}，{first['warrantyExpireDate']}）。"
        )
    else:
        answer = f"当前数据范围内没有{scope_label}的资产。"
    return SemanticResult(
        columns=list(_ASSET_LIST_COLUMNS),
        rows=out_rows,
        total=total,
        metrics=[
            {"label": "资产数", "value": total},
            {"label": "原值合计（元）", "value": _money(total_value)},
        ],
        explanation=(
            "口径：未删除且状态为在用/闲置的资产，"
            + (
                f"保修到期日已早于今天（最多回溯 365 天）"
                if expired_only
                else f"保修到期日在今天起 {days} 天内"
            )
            + "；日期按 UTC 自然日计算，仅统计当前用户数据范围内的资产。"
        ),
        answer=answer,
    )


# --------------------------------------------------------------------------- #
# 2) maintenance_due
# --------------------------------------------------------------------------- #
async def query_maintenance_due(
    db: AsyncSession, ctx: PermissionContext, params: dict, limit: int
) -> SemanticResult:
    today = _today()
    days = _clamp_days((params or {}).get("days"), 30)
    upper = today + timedelta(days=days)

    conditions = await asset_base_conditions(db, ctx)
    apply_dimension_filters(conditions, params, use_status=False)
    conditions.extend(
        [
            AssetMaintenanceLog.next_maintenance_date.isnot(None),
            AssetMaintenanceLog.next_maintenance_date >= today,
            AssetMaintenanceLog.next_maintenance_date <= upper,
            Asset.status.in_(_ACTIVE_STATUSES),
        ]
    )

    join_base = (
        lambda stmt: stmt.join(Asset, Asset.id == AssetMaintenanceLog.asset_id)
        .outerjoin(Category, Category.id == Asset.category_id)
        .outerjoin(Department, Department.id == Asset.department_id)
    )

    total = await _aggregate(
        db,
        join_base(select(func.count(AssetMaintenanceLog.id)).select_from(AssetMaintenanceLog)).where(
            *conditions
        ),
    )
    stmt = join_base(
        select(AssetMaintenanceLog, Asset, Department.name).select_from(AssetMaintenanceLog)
    ).where(*conditions)
    stmt = stmt.order_by(
        AssetMaintenanceLog.next_maintenance_date.asc(), AssetMaintenanceLog.id.asc()
    ).limit(limit)
    rows = (await db.execute(stmt)).all()

    out_rows: list[dict[str, Any]] = []
    for row in rows:
        log_row, asset, department_name = row[0], row[1], row[2]
        next_date = _as_date(log_row.next_maintenance_date)
        out_rows.append(
            {
                "assetCode": asset.asset_code,
                "name": asset.name,
                "departmentName": department_name,
                "maintenanceType": log_row.maintenance_type,
                "nextMaintenanceDate": _iso(next_date),
                "daysRemaining": (next_date - today).days if next_date else None,
                "vendor": log_row.vendor,
                "cost": _plain_money(log_row.cost),
            }
        )

    total = int(total[0] or 0)
    if out_rows:
        first = out_rows[0]
        answer = (
            f"未来 {days} 天内有 {total} 条维保计划到期；最近一条是「{first['name']}」"
            f"（{first['assetCode']}）的{first['maintenanceType']}，计划日期 {first['nextMaintenanceDate']}。"
        )
    else:
        answer = f"未来 {days} 天内没有维保计划到期。"
    return SemanticResult(
        columns=_cols(
            ("assetCode", "资产编号"),
            ("name", "名称"),
            ("departmentName", "部门"),
            ("maintenanceType", "维保类型"),
            ("nextMaintenanceDate", "计划维保日期"),
            ("daysRemaining", "剩余天数"),
            ("vendor", "维保商"),
            ("cost", "维保费用"),
        ),
        rows=out_rows,
        total=total,
        metrics=[{"label": "待维保记录数", "value": total}],
        explanation=(
            f"口径：维保记录中下次维保日期在今天起 {days} 天内、且资产状态为在用/闲置的记录；"
            "同一资产可能有多条维保记录；仅统计当前用户数据范围内的资产。"
        ),
        answer=answer,
    )


# --------------------------------------------------------------------------- #
# 3) idle_assets
# --------------------------------------------------------------------------- #
async def query_idle_assets(
    db: AsyncSession, ctx: PermissionContext, params: dict, limit: int
) -> SemanticResult:
    now = _now()
    idle_days = _as_int((params or {}).get("idleDays"))
    if idle_days is not None:
        idle_days = max(1, min(idle_days, 3650))

    conditions = await asset_base_conditions(db, ctx)
    apply_dimension_filters(conditions, params, use_status=False)
    conditions.append(Asset.status == AssetStatus.IDLE)
    last_touch = func.coalesce(Asset.updated_at, Asset.created_at)
    if idle_days:
        conditions.append(last_touch < now - timedelta(days=idle_days))

    total, total_value = await _aggregate(
        db,
        select(
            func.count(Asset.id),
            func.coalesce(func.sum(Asset.purchase_price), 0),
        )
        .select_from(Asset)
        .outerjoin(Category, Category.id == Asset.category_id)
        .outerjoin(Department, Department.id == Asset.department_id)
        .where(*conditions),
    )
    stmt = asset_joins(select(Asset, Category.name, Department.name)).where(*conditions)
    stmt = stmt.order_by(last_touch.asc(), Asset.id.asc()).limit(limit)
    rows = (await db.execute(stmt)).all()

    out_rows: list[dict[str, Any]] = []
    longest: int | None = None
    for row in rows:
        asset = row[0]
        touched = _as_utc(asset.updated_at or asset.created_at)
        idle_for = (now - touched).days if touched else None
        if idle_for is not None:
            longest = idle_for if longest is None else max(longest, idle_for)
        out_rows.append(
            {
                "assetCode": asset.asset_code,
                "name": asset.name,
                "categoryName": row[1],
                "departmentName": row[2],
                "purchaseDate": _iso(_as_date(asset.purchase_date)),
                "purchasePrice": _money(asset.purchase_price),
                "idleDays": idle_for,
                "lastUpdatedAt": _iso(_as_utc(asset.updated_at or asset.created_at)),
            }
        )

    total = int(total or 0)
    value = _money(total_value)
    if idle_days:
        answer = f"已闲置超过 {idle_days} 天的资产共 {total} 台，原值合计 {value:.2f} 元。"
    else:
        answer = f"当前共有 {total} 台闲置资产，原值合计 {value:.2f} 元。"
    if longest is not None and total:
        answer += f"闲置时间最长的一台已 {longest} 天未变动。"

    return SemanticResult(
        columns=_cols(
            ("assetCode", "资产编号"),
            ("name", "名称"),
            ("categoryName", "分类"),
            ("departmentName", "部门"),
            ("purchaseDate", "购入日期"),
            ("purchasePrice", "购入价格"),
            ("idleDays", "闲置天数"),
            ("lastUpdatedAt", "最近变动时间"),
        ),
        rows=out_rows,
        total=total,
        metrics=[
            {"label": "闲置资产数", "value": total},
            {"label": "闲置资产原值合计（元）", "value": value},
        ],
        explanation=(
            "口径：状态为「闲置」且未删除的资产"
            + (f"，且最近变动时间距今天超过 {idle_days} 天" if idle_days else "")
            + "；闲置时长以最近更新时间起算（从未更新则取创建时间）；仅统计当前用户数据范围内的资产。"
        ),
        answer=answer,
    )


# --------------------------------------------------------------------------- #
# 4) assets_by_department
# --------------------------------------------------------------------------- #
async def query_assets_by_department(
    db: AsyncSession, ctx: PermissionContext, params: dict, limit: int
) -> SemanticResult:
    conditions = await asset_base_conditions(db, ctx)
    apply_dimension_filters(conditions, params, use_status=True)
    count_expr = func.count(Asset.id)
    value_expr = func.coalesce(func.sum(Asset.purchase_price), 0)

    stmt = (
        asset_joins(select(Department.id, Department.name, count_expr, value_expr))
        .where(*conditions)
        .group_by(Department.id, Department.name)
        .order_by(count_expr.desc(), Department.name.asc())
        .limit(limit)
    )
    rows = (await db.execute(stmt)).all()

    headcount: dict[int | None, int] = {}
    for row in (
        await db.execute(
            select(User.department_id, func.count(User.id))
            .where(User.deleted_at.is_(None))
            .group_by(User.department_id)
        )
    ).all():
        headcount[row[0]] = int(row[1] or 0)

    out_rows: list[dict[str, Any]] = []
    total_assets = 0
    total_value = 0.0
    for row in rows:
        department_id, name, count, value = row[0], row[1], int(row[2] or 0), _money(row[3])
        people = headcount.get(department_id) or None
        out_rows.append(
            {
                "departmentId": department_id,
                "departmentName": name or "未分配部门",
                "assetCount": count,
                "totalValue": value,
                "headcount": people,
                "perCapita": round(count / people, 2) if people else None,
            }
        )
        total_assets += count
        total_value += value

    if out_rows:
        top = out_rows[0]
        answer = (
            f"共 {len(out_rows)} 个部门/单位持有 {total_assets} 台资产，原值合计 {total_value:.2f} 元；"
            f"资产最多的是「{top['departmentName']}」（{top['assetCount']} 台"
            + (f"，人均 {top['perCapita']} 台" if top["perCapita"] is not None else "")
            + "）。"
        )
    else:
        answer = "在您的数据范围内没有符合条件的资产。"

    return SemanticResult(
        columns=_cols(
            ("departmentName", "部门"),
            ("assetCount", "资产数量"),
            ("totalValue", "原值合计"),
            ("headcount", "在册人数"),
            ("perCapita", "人均资产数"),
        ),
        rows=out_rows,
        total=len(out_rows),
        metrics=[
            {"label": "部门数", "value": len(out_rows)},
            {"label": "资产总数", "value": total_assets},
            {"label": "原值合计（元）", "value": round(total_value, 2)},
        ],
        explanation=(
            "口径：按资产当前所属部门分组；人均资产数 = 部门资产数 ÷ 部门在册用户数（未填写部门的用户不计入）；"
            "未填写部门的资产归入「未分配部门」；仅统计当前用户数据范围内的资产。"
        ),
        answer=answer,
    )


# --------------------------------------------------------------------------- #
# 5) asset_value
# --------------------------------------------------------------------------- #
async def query_asset_value(
    db: AsyncSession, ctx: PermissionContext, params: dict, limit: int
) -> SemanticResult:
    params = params or {}
    value_mode = "net" if params.get("valueMode") == "net" else "gross"

    conditions = await asset_base_conditions(db, ctx)
    apply_dimension_filters(conditions, params, use_status=False)

    total, gross, priced, avg_price = await _aggregate(
        db,
        select(
            func.count(Asset.id),
            func.coalesce(func.sum(Asset.purchase_price), 0),
            func.count(Asset.purchase_price),
            func.coalesce(func.avg(Asset.purchase_price), 0),
        )
        .select_from(Asset)
        .outerjoin(Category, Category.id == Asset.category_id)
        .outerjoin(Department, Department.id == Asset.department_id)
        .where(*conditions),
    )
    count_expr = func.count(Asset.id)
    value_expr = func.coalesce(func.sum(Asset.purchase_price), 0)
    stmt = (
        asset_joins(select(Category.name, count_expr, value_expr))
        .where(*conditions)
        .group_by(Category.id, Category.name)
        .order_by(value_expr.desc(), Category.name.asc())
        .limit(limit)
    )
    category_rows = (await db.execute(stmt)).all()

    out_rows = [
        {
            "categoryName": row[0] or "未分类",
            "assetCount": int(row[1] or 0),
            "totalValue": _money(row[2]),
        }
        for row in category_rows
    ]

    total = int(total or 0)
    gross_value = _money(gross)
    avg_value = _money(avg_price)
    metrics: list[dict[str, Any]] = [
        {"label": "资产总数", "value": total},
        {"label": "原值合计（元）", "value": gross_value},
        {"label": "平均单价（元）", "value": avg_value},
    ]
    answer = f"当前数据范围内共 {total} 台资产，原值合计 {gross_value:.2f} 元，平均单价 {avg_value:.2f} 元。"
    explanation = (
        "口径：原值取购入价格（purchase_price）之和，未填写价格的资产计入数量但不计入金额；"
        "平均单价 = 原值合计 ÷ 已填写价格的资产数；仅统计未删除且在当前用户数据范围内的资产。"
    )

    if value_mode == "net":
        latest = (
            select(
                DepreciationSnapshot.asset_id.label("asset_id"),
                func.max(DepreciationSnapshot.period).label("period"),
            )
            .group_by(DepreciationSnapshot.asset_id)
            .subquery()
        )
        net_sum, snapshot_count = await _aggregate(
            db,
            select(
                func.coalesce(func.sum(DepreciationSnapshot.book_value), 0),
                func.count(DepreciationSnapshot.id),
            )
            .select_from(DepreciationSnapshot)
            .join(Asset, Asset.id == DepreciationSnapshot.asset_id)
            .outerjoin(Category, Category.id == Asset.category_id)
            .outerjoin(Department, Department.id == Asset.department_id)
            .join(
                latest,
                (DepreciationSnapshot.asset_id == latest.c.asset_id)
                & (DepreciationSnapshot.period == latest.c.period),
            )
            .where(*conditions),
        )
        net_value = _money(net_sum)
        metrics.append({"label": "账面净值合计（元）", "value": net_value})
        if int(snapshot_count or 0) > 0:
            answer += f"最近一期折旧快照的账面净值合计 {net_value:.2f} 元（{int(snapshot_count)} 台资产）。"
        else:
            answer += "尚未生成折旧快照，暂时无法给出账面净值。"
        explanation += "账面净值取每台资产最近一期折旧快照的账面价值（depreciation_snapshots.book_value）之和。"

    return SemanticResult(
        columns=_cols(
            ("categoryName", "分类"),
            ("assetCount", "资产数量"),
            ("totalValue", "原值合计"),
        ),
        rows=out_rows,
        total=len(out_rows),
        metrics=metrics,
        explanation=explanation,
        answer=answer,
    )


# --------------------------------------------------------------------------- #
# 6) purchase_summary
# --------------------------------------------------------------------------- #
async def query_purchase_summary(
    db: AsyncSession, ctx: PermissionContext, params: dict, limit: int
) -> SemanticResult:
    conditions: list = []
    scope = purchase_scope_condition(ctx, PurchaseRequest)
    if scope is not None:
        conditions.append(scope)
    start, end = _window_datetimes(params, default_days=None)
    if start is not None:
        conditions.append(PurchaseRequest.created_at >= start)
    if end is not None:
        conditions.append(PurchaseRequest.created_at < end)

    amount = func.coalesce(PurchaseRequest.actual_price, PurchaseRequest.estimated_price)
    count, estimated, actual, total_amount = await _aggregate(
        db,
        select(
            func.count(PurchaseRequest.id),
            func.coalesce(func.sum(PurchaseRequest.estimated_price), 0),
            func.coalesce(func.sum(PurchaseRequest.actual_price), 0),
            func.coalesce(func.sum(amount), 0),
        ).where(*conditions),
    )
    stmt = (
        select(
            PurchaseRequest.status,
            func.count(PurchaseRequest.id),
            func.coalesce(func.sum(amount), 0),
        )
        .where(*conditions)
        .group_by(PurchaseRequest.status)
        .order_by(func.count(PurchaseRequest.id).desc())
        .limit(limit)
    )
    status_rows = (await db.execute(stmt)).all()
    out_rows = [
        {
            "status": _status_code(row[0]),
            "statusLabel": _label(PURCHASE_STATUS_LABELS, row[0]),
            "count": int(row[1] or 0),
            "amount": _money(row[2]),
        }
        for row in status_rows
    ]

    count = int(count or 0)
    window_text = "所选时间范围内" if (start or end) else "全部时间"
    if out_rows:
        detail = "、".join(f"{item['statusLabel']} {item['count']} 条" for item in out_rows[:4])
        answer = f"{window_text}共有 {count} 条采购申请，金额合计 {_money(total_amount):.2f} 元（{detail}）。"
    else:
        answer = f"{window_text}没有采购申请记录。"
    return SemanticResult(
        columns=_cols(
            ("statusLabel", "申请状态"),
            ("count", "申请数量"),
            ("amount", "金额合计"),
        ),
        rows=out_rows,
        total=len(out_rows),
        metrics=[
            {"label": "申请数量", "value": count},
            {"label": "金额合计（元）", "value": _money(total_amount)},
            {"label": "预估金额合计（元）", "value": _money(estimated)},
            {"label": "实际金额合计（元）", "value": _money(actual)},
        ],
        explanation=(
            "口径：金额 = 已采购的申请取实际价格（actual_price），其余取预估价格（estimated_price）；"
            "时间按申请创建时间（UTC）；非审批/采购/审计角色仅能统计本人提交的采购申请。"
        ),
        answer=answer,
    )


# --------------------------------------------------------------------------- #
# 7) recent_changes
# --------------------------------------------------------------------------- #
async def query_recent_changes(
    db: AsyncSession, ctx: PermissionContext, params: dict, limit: int
) -> SemanticResult:
    params = params or {}
    conditions: list = []
    start, end = _window_datetimes(params, default_days=7)
    if start is not None:
        conditions.append(AuditLog.created_at >= start)
    if end is not None:
        conditions.append(AuditLog.created_at < end)
    keyword = params.get("keyword")
    if isinstance(keyword, str) and keyword.strip():
        like = f"%{keyword.strip()}%"
        conditions.append(
            or_(
                AuditLog.change_summary.ilike(like),
                AuditLog.asset_code.ilike(like),
                AuditLog.actor_name.ilike(like),
            )
        )
    scope = await asset_scope_condition(db, ctx)
    if scope is not None:
        # Scoped callers only see audit entries tied to an asset they can see.
        conditions.append(AuditLog.asset_code.in_(select(Asset.asset_code).where(scope)))

    total = await _aggregate(db, select(func.count(AuditLog.id)).where(*conditions))
    stmt = (
        select(AuditLog)
        .where(*conditions)
        .order_by(AuditLog.created_at.desc(), AuditLog.id.desc())
        .limit(limit)
    )
    logs = (await db.execute(stmt)).scalars().all()

    out_rows = [
        {
            "createdAt": _iso(log_row.created_at),
            "bizType": log_row.biz_type,
            "bizTypeLabel": BIZ_TYPE_LABELS.get(log_row.biz_type, log_row.biz_type),
            "action": log_row.action,
            "actionLabel": ACTION_LABELS.get(log_row.action, log_row.action),
            "assetCode": log_row.asset_code,
            "actorName": log_row.actor_name,
            "changeSummary": log_row.change_summary,
        }
        for log_row in logs
    ]

    total = int(total[0] or 0)
    days_text = "所选时间范围内" if (start or end) else "最近 7 天内"
    if out_rows:
        first = out_rows[0]
        answer = (
            f"{days_text}共有 {total} 条操作记录；最新一条：{first['actorName'] or '系统'} 于 "
            f"{first['createdAt']} 对 {first['assetCode'] or first['bizTypeLabel']} "
            f"执行了「{first['actionLabel']}」"
            + (f"（{first['changeSummary']}）" if first["changeSummary"] else "")
            + "。"
        )
    else:
        answer = f"{days_text}没有操作记录。"
    return SemanticResult(
        columns=_cols(
            ("createdAt", "时间"),
            ("bizTypeLabel", "业务类型"),
            ("actionLabel", "操作"),
            ("assetCode", "资产编号"),
            ("actorName", "操作人"),
            ("changeSummary", "摘要"),
        ),
        rows=out_rows,
        total=total,
        metrics=[{"label": "操作记录数", "value": total}],
        explanation=(
            "口径：读取审计日志并按时间倒序；时间按日志创建时间（UTC），未指定时间窗时默认最近 7 天；"
            "受限数据范围的用户只能看到其可见资产相关的记录。"
        ),
        answer=answer,
    )


# --------------------------------------------------------------------------- #
# 8) overdue_returns
# --------------------------------------------------------------------------- #
async def query_overdue_returns(
    db: AsyncSession, ctx: PermissionContext, params: dict, limit: int
) -> SemanticResult:
    today = _today()
    conditions = await asset_base_conditions(db, ctx)
    apply_dimension_filters(conditions, params, use_status=False)
    conditions.extend(
        [
            AssetTransferLog.expected_return_date.isnot(None),
            AssetTransferLog.expected_return_date < today,
            AssetTransferLog.returned_at.is_(None),
        ]
    )
    join_base = (
        lambda stmt: stmt.join(Asset, Asset.id == AssetTransferLog.asset_id)
        .outerjoin(Category, Category.id == Asset.category_id)
        .outerjoin(Department, Department.id == Asset.department_id)
    )
    total = await _aggregate(
        db,
        join_base(
            select(func.count(AssetTransferLog.id)).select_from(AssetTransferLog)
        ).where(*conditions),
    )
    stmt = join_base(
        select(
            AssetTransferLog,
            Asset.asset_code,
            Asset.name,
            Department.name,
            User.full_name,
            User.username,
        ).select_from(AssetTransferLog)
    )
    stmt = (
        stmt.outerjoin(User, User.id == AssetTransferLog.to_user_id)
        .where(*conditions)
        .order_by(AssetTransferLog.expected_return_date.asc(), AssetTransferLog.id.asc())
        .limit(limit)
    )
    rows = (await db.execute(stmt)).all()

    out_rows: list[dict[str, Any]] = []
    for row in rows:
        log_row = row[0]
        due = _as_date(log_row.expected_return_date)
        out_rows.append(
            {
                "assetCode": row[1],
                "assetName": row[2],
                "departmentName": row[3],
                "transferType": log_row.transfer_type,
                "transferTypeLabel": TRANSFER_TYPE_LABELS.get(
                    log_row.transfer_type, log_row.transfer_type
                ),
                "borrowerName": row[4] or row[5],
                "expectedReturnDate": _iso(due),
                "overdueDays": (today - due).days if due else None,
                "reason": log_row.reason,
            }
        )

    total = int(total[0] or 0)
    if out_rows:
        first = out_rows[0]
        answer = (
            f"当前有 {total} 条领用/调拨记录逾期未归还；逾期最久的是「{first['assetName']}」"
            f"（{first['assetCode']}），应于 {first['expectedReturnDate']} 归还，已逾期 {first['overdueDays']} 天。"
        )
    else:
        answer = "当前没有逾期未归还的记录。"
    return SemanticResult(
        columns=_cols(
            ("assetCode", "资产编号"),
            ("assetName", "资产名称"),
            ("departmentName", "部门"),
            ("transferTypeLabel", "类型"),
            ("borrowerName", "领用人"),
            ("expectedReturnDate", "预计归还日"),
            ("overdueDays", "逾期天数"),
            ("reason", "事由"),
        ),
        rows=out_rows,
        total=total,
        metrics=[{"label": "逾期未归还记录数", "value": total}],
        explanation=(
            "口径：填写了预计归还日、已超过预计归还日（按 UTC 自然日）且尚未登记归还（returned_at 为空）的领用/调拨记录；"
            "仅统计当前用户数据范围内的资产。"
        ),
        answer=answer,
    )


# --------------------------------------------------------------------------- #
# 9) stocktake_diff
# --------------------------------------------------------------------------- #
async def query_stocktake_diff(
    db: AsyncSession, ctx: PermissionContext, params: dict, limit: int
) -> SemanticResult:
    conditions = await asset_base_conditions(db, ctx)
    apply_dimension_filters(conditions, params, use_status=True)
    conditions.extend(
        [
            StocktakeItem.result.in_(("missing", "moved")),
            Stocktake.status.in_(("in_progress", "completed")),
        ]
    )
    join_base = (
        lambda stmt: stmt.join(Stocktake, Stocktake.id == StocktakeItem.stocktake_id)
        .join(Asset, Asset.id == StocktakeItem.asset_id)
        .outerjoin(Category, Category.id == Asset.category_id)
        .outerjoin(Department, Department.id == Asset.department_id)
    )
    total, missing, moved = await _aggregate(
        db,
        join_base(
            select(
                func.count(StocktakeItem.id),
                func.count(StocktakeItem.id).filter(StocktakeItem.result == "missing"),
                func.count(StocktakeItem.id).filter(StocktakeItem.result == "moved"),
            ).select_from(StocktakeItem)
        ).where(*conditions),
    )
    stmt = join_base(
        select(
            StocktakeItem,
            Stocktake.code,
            Stocktake.name,
            Stocktake.status,
            Asset.asset_code,
            Asset.name,
            Department.name,
        ).select_from(StocktakeItem)
    ).where(*conditions)
    stmt = stmt.order_by(Stocktake.id.desc(), StocktakeItem.id.asc()).limit(limit)
    rows = (await db.execute(stmt)).all()

    out_rows = [
        {
            "stocktakeCode": row[1],
            "stocktakeName": row[2],
            "stocktakeStatus": row[3],
            "stocktakeStatusLabel": _label(STOCKTAKE_STATUS_LABELS, row[3]),
            "assetCode": row[4],
            "assetName": row[5],
            "departmentName": row[6],
            "expectedStatus": row[0].expected_status,
            "actualStatus": row[0].actual_status,
            "result": row[0].result,
            "resultLabel": _label(STOCKTAKE_RESULT_LABELS, row[0].result),
            "note": row[0].note,
            "checkedAt": _iso(row[0].checked_at),
        }
        for row in rows
    ]

    total = int(total or 0)
    missing = int(missing or 0)
    moved = int(moved or 0)
    if total:
        answer = f"共发现 {total} 项盘点差异，其中盘亏 {missing} 项、位置变动 {moved} 项。"
    else:
        answer = "进行中和已完成的盘点中没有差异记录。"
    return SemanticResult(
        columns=_cols(
            ("stocktakeCode", "盘点单号"),
            ("stocktakeName", "盘点名称"),
            ("stocktakeStatusLabel", "盘点状态"),
            ("assetCode", "资产编号"),
            ("assetName", "资产名称"),
            ("departmentName", "部门"),
            ("resultLabel", "盘点结果"),
            ("expectedStatus", "账面状态"),
            ("actualStatus", "实盘状态"),
            ("checkedAt", "盘点时间"),
        ),
        rows=out_rows,
        total=total,
        metrics=[
            {"label": "差异项数", "value": total},
            {"label": "盘亏项数", "value": missing},
            {"label": "位置变动项数", "value": moved},
        ],
        explanation=(
            "口径：盘点状态为「进行中」或「已完成」的盘点单中，结果为「盘亏（missing）」或「位置变动（moved）」的明细；"
            "仅统计当前用户数据范围内的资产。"
        ),
        answer=answer,
    )


# --------------------------------------------------------------------------- #
# 10) disposal_pending
# --------------------------------------------------------------------------- #
async def query_disposal_pending(
    db: AsyncSession, ctx: PermissionContext, params: dict, limit: int
) -> SemanticResult:
    now = _now()
    conditions = await asset_base_conditions(db, ctx)
    apply_dimension_filters(conditions, params, use_status=True)
    conditions.append(AssetDisposal.status == "pending")

    join_base = (
        lambda stmt: stmt.join(Asset, Asset.id == AssetDisposal.asset_id)
        .outerjoin(Category, Category.id == Asset.category_id)
        .outerjoin(Department, Department.id == Asset.department_id)
    )
    total, residual_sum, oldest = await _aggregate(
        db,
        join_base(
            select(
                func.count(AssetDisposal.id),
                func.coalesce(func.sum(AssetDisposal.residual_value), 0),
                func.min(AssetDisposal.created_at),
            ).select_from(AssetDisposal)
        ).where(*conditions),
    )
    stmt = join_base(
        select(
            AssetDisposal,
            Asset.asset_code,
            Asset.name,
            Department.name,
            User.full_name,
            User.username,
        ).select_from(AssetDisposal)
    ).where(*conditions)
    stmt = (
        stmt.outerjoin(User, User.id == AssetDisposal.requested_by)
        .order_by(AssetDisposal.created_at.asc(), AssetDisposal.id.asc())
        .limit(limit)
    )
    rows = (await db.execute(stmt)).all()

    out_rows: list[dict[str, Any]] = []
    for row in rows:
        disposal = row[0]
        created = _as_utc(disposal.created_at)
        out_rows.append(
            {
                "assetCode": row[1],
                "assetName": row[2],
                "departmentName": row[3],
                "reason": disposal.reason,
                "residualValue": _plain_money(disposal.residual_value),
                "status": disposal.status,
                "requestedBy": row[4] or row[5],
                "createdAt": _iso(created),
                "pendingDays": (now - created).days if created else None,
            }
        )

    total = int(total or 0)
    oldest_dt = _as_utc(oldest)
    oldest_days = (now - oldest_dt).days if oldest_dt else None
    if total:
        answer = f"当前有 {total} 条待审批的报废申请"
        if oldest_days is not None:
            answer += f"，等待最久的一条已提交 {oldest_days} 天"
        if out_rows:
            first = out_rows[0]
            answer += f"（{first['assetCode']} {first['assetName']}：{first['reason']}）"
        answer += "。"
    else:
        answer = "当前没有待审批的报废申请。"
    return SemanticResult(
        columns=_cols(
            ("assetCode", "资产编号"),
            ("assetName", "资产名称"),
            ("departmentName", "部门"),
            ("reason", "报废原因"),
            ("residualValue", "预计残值"),
            ("requestedBy", "申请人"),
            ("createdAt", "申请时间"),
            ("pendingDays", "已等待天数"),
        ),
        rows=out_rows,
        total=total,
        metrics=[
            {"label": "待审批报废申请数", "value": total},
            {"label": "预计残值合计（元）", "value": _money(residual_sum)},
        ],
        explanation=(
            "口径：报废处置记录中状态为「待审批（pending）」的申请；"
            "仅统计当前用户数据范围内的资产。"
        ),
        answer=answer,
    )


# --------------------------------------------------------------------------- #
# 11) top_suppliers
# --------------------------------------------------------------------------- #
async def query_top_suppliers(
    db: AsyncSession, ctx: PermissionContext, params: dict, limit: int
) -> SemanticResult:
    params = params or {}
    requested = _as_int(params.get("limit"))
    top_n = max(1, min(requested or 10, 50, limit))

    conditions: list = [PurchaseRequest.supplier_id.isnot(None)]
    scope = purchase_scope_condition(ctx, PurchaseRequest)
    if scope is not None:
        conditions.append(scope)
    start, end = _window_datetimes(params, default_days=None)
    if start is not None:
        conditions.append(PurchaseRequest.created_at >= start)
    if end is not None:
        conditions.append(PurchaseRequest.created_at < end)

    amount = func.coalesce(PurchaseRequest.actual_price, PurchaseRequest.estimated_price)
    stmt = (
        select(
            Supplier.id,
            Supplier.name,
            func.count(PurchaseRequest.id),
            func.coalesce(func.sum(amount), 0),
        )
        .join(Supplier, Supplier.id == PurchaseRequest.supplier_id)
        .where(*conditions)
        .group_by(Supplier.id, Supplier.name)
        .order_by(func.sum(amount).desc(), Supplier.name.asc())
        .limit(top_n)
    )
    rows = (await db.execute(stmt)).all()
    out_rows = [
        {
            "supplierId": row[0],
            "supplierName": row[1],
            "requestCount": int(row[2] or 0),
            "totalAmount": _money(row[3]),
        }
        for row in rows
    ]
    total_amount = sum(item["totalAmount"] for item in out_rows)
    if out_rows:
        top = out_rows[0]
        answer = (
            f"采购金额最高的供应商是「{top['supplierName']}」，共 {top['requestCount']} 条申请、"
            f"金额 {top['totalAmount']:.2f} 元；前 {len(out_rows)} 名合计 {total_amount:.2f} 元。"
        )
    else:
        answer = "所选范围内没有带供应商的采购申请。"
    return SemanticResult(
        columns=_cols(
            ("supplierName", "供应商"),
            ("requestCount", "申请数量"),
            ("totalAmount", "采购金额合计"),
        ),
        rows=out_rows,
        total=len(out_rows),
        metrics=[
            {"label": "供应商数", "value": len(out_rows)},
            {"label": "采购金额合计（元）", "value": round(total_amount, 2)},
        ],
        explanation=(
            f"口径：按采购申请的供应商分组，取金额前 {top_n} 名；金额 = 已采购取实际价、其余取预估价；"
            "非审批/采购/审计角色仅能统计本人提交的采购申请。"
        ),
        answer=answer,
    )


# --------------------------------------------------------------------------- #
# 12) count_by_status
# --------------------------------------------------------------------------- #
async def query_count_by_status(
    db: AsyncSession, ctx: PermissionContext, params: dict, limit: int
) -> SemanticResult:
    conditions = await asset_base_conditions(db, ctx)
    apply_dimension_filters(conditions, params, use_status=True)
    count_expr = func.count(Asset.id)
    value_expr = func.coalesce(func.sum(Asset.purchase_price), 0)
    stmt = (
        asset_joins(select(Asset.status, count_expr, value_expr))
        .where(*conditions)
        .group_by(Asset.status)
        .order_by(count_expr.desc())
        .limit(limit)
    )
    rows = (await db.execute(stmt)).all()

    total = sum(int(row[1] or 0) for row in rows)
    out_rows: list[dict[str, Any]] = []
    for row in rows:
        count = int(row[1] or 0)
        out_rows.append(
            {
                "status": _status_code(row[0]),
                "statusLabel": status_label(row[0]),
                "count": count,
                "totalValue": _money(row[2]),
                "ratio": round(count / total * 100, 1) if total else 0.0,
            }
        )

    if out_rows:
        detail = "、".join(f"{item['statusLabel']} {item['count']} 台" for item in out_rows)
        answer = f"当前数据范围内共 {total} 台资产：{detail}。"
    else:
        answer = "当前数据范围内没有资产。"
    return SemanticResult(
        columns=_cols(
            ("statusLabel", "状态"),
            ("count", "资产数量"),
            ("ratio", "占比（%）"),
            ("totalValue", "原值合计"),
        ),
        rows=out_rows,
        total=len(out_rows),
        metrics=[
            {"label": "资产总数", "value": total},
            {"label": "状态种类数", "value": len(out_rows)},
        ],
        explanation=(
            "口径：按资产状态分组统计未删除的资产，状态枚举为 in_use 在用 / idle 闲置 / "
            "maintenance 维修中 / retired 已退役 / scrapped 已报废；仅统计当前用户数据范围内的资产。"
        ),
        answer=answer,
    )


# --------------------------------------------------------------------------- #
# 13) search_assets
# --------------------------------------------------------------------------- #
async def query_search_assets(
    db: AsyncSession, ctx: PermissionContext, params: dict, limit: int
) -> SemanticResult:
    params = params or {}
    keyword = params.get("keyword")
    keyword = keyword.strip() if isinstance(keyword, str) else ""
    has_filter = any(
        isinstance(params.get(key), str) and params[key].strip()
        for key in ("departmentName", "categoryName", "status")
    )
    columns = _cols(
        ("assetCode", "资产编号"),
        ("name", "名称"),
        ("serialNumber", "序列号"),
        ("categoryName", "分类"),
        ("departmentName", "部门"),
        ("assigneeName", "使用人"),
        ("statusLabel", "状态"),
        ("brand", "品牌"),
        ("model", "型号"),
        ("location", "存放地点"),
        ("purchaseDate", "购入日期"),
        ("purchasePrice", "购入价格"),
    )
    if not keyword and not has_filter:
        return SemanticResult(
            columns=columns,
            rows=[],
            total=0,
            metrics=[],
            explanation="未提供可检索的关键词或筛选条件，未执行查询。",
            answer=(
                "请提供要查找的设备名称、资产编号、序列号或品牌型号，"
                "例如：找一下资产编号为 ASSET-2026-000001 的设备。"
            ),
        )

    conditions = await asset_base_conditions(db, ctx)
    apply_dimension_filters(conditions, params, use_status=True)
    if keyword:
        like = f"%{keyword}%"
        conditions.append(
            or_(
                Asset.name.ilike(like),
                Asset.asset_code.ilike(like),
                Asset.serial_number.ilike(like),
                Asset.brand.ilike(like),
                Asset.model.ilike(like),
                Asset.location.ilike(like),
            )
        )

    total_row = await _aggregate(
        db,
        select(func.count(Asset.id))
        .select_from(Asset)
        .outerjoin(Category, Category.id == Asset.category_id)
        .outerjoin(Department, Department.id == Asset.department_id)
        .where(*conditions),
    )
    stmt = asset_joins(select(Asset, Category.name, Department.name)).where(*conditions)
    stmt = (
        stmt.outerjoin(User, User.id == Asset.assigned_to)
        .add_columns(User.full_name, User.username)
        .order_by(Asset.id.desc())
        .limit(limit)
    )
    rows = (await db.execute(stmt)).all()

    out_rows: list[dict[str, Any]] = []
    for row in rows:
        asset = row[0]
        out_rows.append(
            {
                "assetCode": asset.asset_code,
                "name": asset.name,
                "serialNumber": asset.serial_number,
                "categoryName": row[1],
                "departmentName": row[2],
                "assigneeName": row[3] or row[4],
                "statusLabel": status_label(asset.status),
                "brand": asset.brand,
                "model": asset.model,
                "location": asset.location,
                "purchaseDate": _iso(_as_date(asset.purchase_date)),
                "purchasePrice": _plain_money(asset.purchase_price),
            }
        )

    total = int(total_row[0] or 0)
    if out_rows:
        first = out_rows[0]
        answer = (
            f"找到 {total} 台匹配的资产；例如「{first['name']}」（{first['assetCode']}，"
            f"{first['statusLabel']}，部门：{first['departmentName'] or '未分配'}，"
            f"使用人：{first['assigneeName'] or '未指定'}）。"
        )
    else:
        hint = f"与「{keyword}」匹配的" if keyword else "符合条件的"
        answer = f"没有找到{hint}资产。"
    return SemanticResult(
        columns=columns,
        rows=out_rows,
        total=total,
        metrics=[{"label": "匹配资产数", "value": total}] if (keyword or has_filter) else [],
        explanation=(
            "口径：按名称、资产编号、序列号、品牌、型号、存放地点模糊匹配（不区分大小写），"
            "可同时按部门/分类/状态过滤；仅统计当前用户数据范围内的资产。"
        ),
        answer=answer,
    )


# --------------------------------------------------------------------------- #
# Dispatch table
# --------------------------------------------------------------------------- #
QueryFn = Callable[[AsyncSession, PermissionContext, dict, int], Awaitable[SemanticResult]]

QUERIES: dict[str, QueryFn] = {
    "warranty_expiring": query_warranty_expiring,
    "maintenance_due": query_maintenance_due,
    "idle_assets": query_idle_assets,
    "assets_by_department": query_assets_by_department,
    "asset_value": query_asset_value,
    "purchase_summary": query_purchase_summary,
    "recent_changes": query_recent_changes,
    "overdue_returns": query_overdue_returns,
    "stocktake_diff": query_stocktake_diff,
    "disposal_pending": query_disposal_pending,
    "top_suppliers": query_top_suppliers,
    "count_by_status": query_count_by_status,
    "search_assets": query_search_assets,
}


async def run_query(
    db: AsyncSession,
    ctx: PermissionContext,
    intent: str,
    params: dict | None = None,
    *,
    max_rows: int | None = None,
) -> dict[str, Any]:
    """Execute a registered intent and return the response payload fragment.

    Returns ``{columns, rows, rowCount, truncated, metrics, explanation, answer}``
    where ``rowCount`` is the number of rows actually returned and
    ``truncated`` is True when the query matched more than ``limit`` rows.
    """
    fn = QUERIES.get(intent)
    if fn is None:
        return {
            "columns": [],
            "rows": [],
            "rowCount": 0,
            "truncated": False,
            "metrics": [],
            "explanation": "未登记的查询意图，未执行任何查询。",
            "answer": "暂时无法把这个问题映射到已支持的统计口径。",
        }
    limit = row_limit(max_rows)
    result = await fn(db, ctx, dict(params or {}), limit)
    total = max(int(result.total or 0), len(result.rows))
    # Project every row onto the declared columns: a row's key set must be
    # exactly ``columns[].key`` (camelCase display fields only, no undeclared
    # raw enum values). Done once here so individual queries cannot drift.
    rows = _project_rows(result.rows, result.columns)
    return {
        "columns": result.columns,
        "rows": rows,
        "rowCount": len(rows),
        "truncated": total > len(rows),
        "metrics": result.metrics,
        "explanation": result.explanation,
        "answer": result.answer,
    }


def _project_rows(
    rows: list[dict[str, Any]], columns: list[dict[str, str]]
) -> list[dict[str, Any]]:
    """Keep only the declared column keys, in column order."""
    column_keys = [item["key"] for item in columns]
    if not column_keys:
        return []
    return [{key: row.get(key) for key in column_keys} for row in rows]
