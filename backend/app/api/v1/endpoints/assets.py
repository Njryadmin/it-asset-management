"""Asset CRUD, import/export and batch operations."""
from __future__ import annotations

import csv
import io
import logging
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from typing import AsyncIterator

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from fastapi.responses import StreamingResponse
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload

from app.core.auth import get_current_active_user, get_permission_context
from app.core.config import settings
from app.core.database import AsyncSessionLocal, get_db
from app.core.rbac import (
    PermissionContext,
    asset_scope_condition,
    department_scope_ids,
    ensure_asset_visible,
)
from app.models.models import (
    Asset,
    AssetStatus,
    AssetTransferLog,
    Category,
    Department,
    Supplier,
    User,
)
from app.schemas.schemas import (
    AssetBatchRequest,
    AssetBatchTransferRequest,
    AssetCreate,
    AssetListResponse,
    AssetResponse,
    AssetUpdate,
)
from app.services.asset_names import apply_names, load_reference_names
from app.services.asset_state import ensure_transition, parse_import_status
from app.services.audit_service import log_action, snapshot

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/assets", tags=["资产管理"])

_ASSET_FIELDS = [
    "name", "asset_code", "serial_number", "category_id", "supplier_id",
    "department_id", "assigned_to", "status", "purchase_date", "purchase_price",
    "warranty_expire_date", "region", "brand", "model", "location",
    "importance_level", "depreciation_years", "depreciation_method", "salvage_rate",
]

_CSV_HEADER = [
    "资产编号", "名称", "序列号", "分类名称", "供应商名称", "部门名称",
    "使用人", "状态", "购入日期", "购入价格", "保修期至",
    "描述", "规格参数", "地区", "品牌", "型号", "存放地点",
    "重要程度", "折旧年限", "折旧方法", "残值率",
]


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _filters(
    keyword: str | None,
    category_id: int | None,
    status: str | None,
    department_id: int | None,
    region: str | None,
) -> list:
    clauses = []
    if keyword:
        like = f"%{keyword.strip()}%"
        clauses.append(
            Asset.name.ilike(like)
            | Asset.asset_code.ilike(like)
            | Asset.serial_number.ilike(like)
        )
    if category_id is not None:
        clauses.append(Asset.category_id == category_id)
    if status:
        try:
            clauses.append(Asset.status == AssetStatus(status))
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=f"无效的资产状态：{status}") from exc
    if department_id is not None:
        clauses.append(Asset.department_id == department_id)
    if region:
        clauses.append(Asset.region.ilike(f"%{region.strip()}%"))
    return clauses


# 智能助手建议卡用到的「数据质量」筛选：值同时接受 snake_case 与 camelCase
_MISSING_FIELDS = {
    "serialnumber": "serial_number",
    "purchasedate": "purchase_date",
    "assignedto": "assigned_to",
}


def _missing_clause(missing: str) -> list:
    key = (missing or "").replace("_", "").strip().lower()
    field = _MISSING_FIELDS.get(key)
    if field is None:
        raise HTTPException(
            status_code=422,
            detail="missing 只能是 serial_number / purchase_date / assigned_to",
        )
    if field == "serial_number":
        return [or_(Asset.serial_number.is_(None), Asset.serial_number == "")]
    if field == "purchase_date":
        return [Asset.purchase_date.is_(None)]
    return [Asset.assigned_to.is_(None)]


def _idle_clauses(idle_days: int) -> list:
    """与 AI 建议/提醒中心一致：闲置状态且最近更新早于 N 天前。"""
    cutoff = _now() - timedelta(days=int(idle_days))
    return [
        Asset.status == AssetStatus.IDLE,
        func.coalesce(Asset.updated_at, Asset.created_at) < cutoff,
    ]


async def _get_asset_or_404(db: AsyncSession, asset_id: int) -> Asset:
    result = await db.execute(select(Asset).where(Asset.id == asset_id))
    asset = result.scalar_one_or_none()
    if asset is None:
        raise HTTPException(status_code=404, detail="资产不存在")
    return asset


async def _validate_references(
    db: AsyncSession,
    *,
    category_id: int | None = None,
    supplier_id: int | None = None,
    department_id: int | None = None,
    assigned_to: int | None = None,
) -> None:
    if category_id is not None and await db.get(Category, category_id) is None:
        raise HTTPException(status_code=404, detail="分类不存在")
    if supplier_id is not None and await db.get(Supplier, supplier_id) is None:
        raise HTTPException(status_code=404, detail="供应商不存在")
    if department_id is not None and await db.get(Department, department_id) is None:
        raise HTTPException(status_code=404, detail="部门不存在")
    if assigned_to is not None:
        user = await db.get(User, assigned_to)
        if user is None or user.deleted_at is not None:
            raise HTTPException(status_code=404, detail="使用人不存在")


async def _assert_unique(
    db: AsyncSession,
    *,
    asset_code: str | None = None,
    serial_number: str | None = None,
    exclude_id: int | None = None,
) -> None:
    if asset_code:
        stmt = select(Asset.id).where(Asset.asset_code == asset_code)
        if exclude_id is not None:
            stmt = stmt.where(Asset.id != exclude_id)
        if (await db.execute(stmt)).scalar_one_or_none() is not None:
            raise HTTPException(status_code=409, detail="资产编号已存在")
    if serial_number:
        stmt = select(Asset.id).where(Asset.serial_number == serial_number)
        if exclude_id is not None:
            stmt = stmt.where(Asset.id != exclude_id)
        if (await db.execute(stmt)).scalar_one_or_none() is not None:
            raise HTTPException(status_code=409, detail="序列号已存在")


async def _assert_department_allowed(
    db: AsyncSession, ctx: PermissionContext, department_id: int | None
) -> None:
    if ctx.unrestricted or department_id is None:
        return
    allowed = await department_scope_ids(db, ctx.department_ids)
    if department_id not in allowed:
        raise HTTPException(status_code=403, detail="无权在该部门下创建或修改资产")


@router.get("", response_model=AssetListResponse)
async def list_assets(
    keyword: str | None = Query(default=None, max_length=100),
    category_id: int | None = Query(default=None),
    status: str | None = Query(default=None),
    department_id: int | None = Query(default=None),
    region: str | None = Query(default=None, max_length=100),
    assigned_to: int | None = Query(default=None, description="按使用人过滤（仍受数据范围限制）"),
    missing: str | None = Query(
        default=None,
        max_length=40,
        description="筛选缺少关键字段的资产：serial_number / purchase_date / assigned_to",
    ),
    idle_days: int | None = Query(
        default=None, ge=1, le=3650, description="闲置超过 N 天（仅闲置状态，按最近更新时间）"
    ),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
    ctx: PermissionContext = Depends(get_permission_context),
) -> AssetListResponse:
    clauses = _filters(keyword, category_id, status, department_id, region)
    if assigned_to is not None:
        clauses.append(Asset.assigned_to == assigned_to)
    if missing:
        clauses.extend(_missing_clause(missing))
    if idle_days is not None:
        clauses.extend(_idle_clauses(idle_days))
    scope = await asset_scope_condition(db, ctx)
    if scope is not None:
        clauses.append(scope)

    total = int(
        (
            await db.execute(
                select(func.count()).select_from(Asset).where(*clauses)
            )
        ).scalar_one()
    )
    rows = (
        await db.execute(
            select(Asset)
            .where(*clauses)
            .order_by(Asset.id.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    ).scalars().all()
    names = await load_reference_names(db, rows)
    items = []
    for asset in rows:
        item = AssetResponse.model_validate(asset)
        apply_names(item, asset, names)
        items.append(item)
    return AssetListResponse(total=total, items=items)


@router.get("/stats")
async def get_asset_stats(
    db: AsyncSession = Depends(get_db),
    ctx: PermissionContext = Depends(get_permission_context),
) -> dict:
    clauses = [Asset.deleted_at.is_(None)]
    scope = await asset_scope_condition(db, ctx)
    if scope is not None:
        clauses.append(scope)

    total = int(
        (await db.execute(select(func.count()).select_from(Asset).where(*clauses))).scalar_one()
    )
    by_status = {
        row[0].value: row[1]
        for row in (
            await db.execute(
                select(Asset.status, func.count(Asset.id)).where(*clauses).group_by(Asset.status)
            )
        ).all()
    }
    by_category = {
        str(row[0]): row[1]
        for row in (
            await db.execute(
                select(Asset.category_id, func.count(Asset.id))
                .where(*clauses)
                .group_by(Asset.category_id)
            )
        ).all()
    }
    return {"total": total, "by_status": by_status, "by_category": by_category}


@router.get("/template")
async def download_asset_template() -> StreamingResponse:
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(_CSV_HEADER)
    writer.writerow([
        "ASSET-2026-000001", "示例资产", "SN123456", "计算机设备", "联想官方旗舰店", "技术部",
        "", "idle", "2026-01-01", "5000.00", "2027-01-01",
        "示例描述", "", "上海", "联想", "ThinkPad X1", "IT机房",
        "normal", "5", "straight-line", "5",
    ])
    return StreamingResponse(
        iter(["\ufeff" + buffer.getvalue()]),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="asset_template.csv"'},
    )


@router.post("/import")
async def import_assets(
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
    actor: User = Depends(get_current_active_user),
    ctx: PermissionContext = Depends(get_permission_context),
) -> dict:
    if not (file.filename or "").lower().endswith(".csv"):
        raise HTTPException(status_code=400, detail="仅支持 CSV 文件")

    content = await file.read(settings.UPLOAD_MAX_BYTES + 1)
    if len(content) > settings.UPLOAD_MAX_BYTES:
        raise HTTPException(
            status_code=413,
            detail=f"文件过大，最大 {settings.UPLOAD_MAX_BYTES // (1024 * 1024)} MB",
        )
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise HTTPException(status_code=400, detail="文件不是有效的 UTF-8 编码") from exc

    categories = {
        c.name: c.id for c in (await db.execute(select(Category))).scalars().all()
    }
    suppliers = {s.name: s.id for s in (await db.execute(select(Supplier))).scalars().all()}
    departments = {d.name: d.id for d in (await db.execute(select(Department))).scalars().all()}
    users_by_name: dict[str, int] = {}
    for user in (await db.execute(select(User).where(User.deleted_at.is_(None)))).scalars().all():
        users_by_name[user.username] = user.id
        if user.full_name:
            users_by_name.setdefault(user.full_name, user.id)

    allowed_departments: set[int] | None = None
    if not ctx.unrestricted:
        allowed_departments = set(await department_scope_ids(db, ctx.department_ids))

    existing_codes = {
        code for (code,) in (await db.execute(select(Asset.asset_code))).all()
    }

    imported = 0
    skipped = 0
    errors: list[str] = []
    pending: list[Asset] = []

    for row_num, row in enumerate(csv.DictReader(io.StringIO(text)), start=2):
        code = (row.get("资产编号") or "").strip()
        name = (row.get("名称") or "").strip()
        if not code or not name:
            errors.append(f"第{row_num}行：缺少资产编号或名称")
            skipped += 1
            continue
        if code in existing_codes:
            errors.append(f"第{row_num}行：资产编号 {code} 已存在")
            skipped += 1
            continue

        category_name = (row.get("分类名称") or "").strip()
        category_id = categories.get(category_name) if category_name else None
        if category_name and category_id is None:
            errors.append(f"第{row_num}行：分类「{category_name}」不存在")
            skipped += 1
            continue
        if category_id is None:
            errors.append(f"第{row_num}行：分类为必填项")
            skipped += 1
            continue

        department_id = departments.get((row.get("部门名称") or "").strip())
        if allowed_departments is not None and department_id not in allowed_departments:
            errors.append(f"第{row_num}行：无权导入到该部门")
            skipped += 1
            continue

        try:
            status = parse_import_status(row.get("状态"))
        except ValueError as exc:
            errors.append(f"第{row_num}行：{exc}")
            skipped += 1
            continue

        def _money(field: str) -> Decimal | None:
            raw = (row.get(field) or "").strip()
            if not raw:
                return None
            try:
                value = Decimal(raw)
            except InvalidOperation as exc:
                raise ValueError(f"{field} 不是有效金额") from exc
            if value < 0:
                raise ValueError(f"{field} 不能为负数")
            return value

        def _date(field: str) -> date | None:
            raw = (row.get(field) or "").strip()
            if not raw:
                return None
            try:
                return date.fromisoformat(raw)
            except ValueError as exc:
                raise ValueError(f"{field} 不是有效日期（应为 YYYY-MM-DD）") from exc

        try:
            purchase_price = _money("购入价格")
            salvage_rate = _money("残值率")
            purchase_date = _date("购入日期")
            warranty_expire_date = _date("保修期至")
            years_raw = (row.get("折旧年限") or "").strip()
            depreciation_years = int(years_raw) if years_raw else None
        except ValueError as exc:
            errors.append(f"第{row_num}行：{exc}")
            skipped += 1
            continue

        pending.append(
            Asset(
                name=name,
                asset_code=code,
                serial_number=(row.get("序列号") or "").strip() or None,
                category_id=category_id,
                supplier_id=suppliers.get((row.get("供应商名称") or "").strip()),
                department_id=department_id,
                assigned_to=users_by_name.get((row.get("使用人") or "").strip()),
                status=status,
                purchase_date=purchase_date,
                purchase_price=purchase_price,
                warranty_expire_date=warranty_expire_date,
                description=(row.get("描述") or "").strip() or None,
                specs=(row.get("规格参数") or "").strip() or None,
                region=(row.get("地区") or "").strip() or None,
                brand=(row.get("品牌") or "").strip() or None,
                model=(row.get("型号") or "").strip() or None,
                location=(row.get("存放地点") or "").strip() or None,
                importance_level=(row.get("重要程度") or "").strip() or None,
                depreciation_years=depreciation_years,
                depreciation_method=(row.get("折旧方法") or "").strip() or None,
                salvage_rate=salvage_rate,
            )
        )
        existing_codes.add(code)
        imported += 1

    if pending:
        db.add_all(pending)
        await db.flush()
        await log_action(
            db,
            biz_type="assets",
            biz_id=None,
            action="IMPORT",
            actor=actor,
            after={"imported": imported, "skipped": skipped},
            summary=f"批量导入资产：成功 {imported} 条，跳过 {skipped} 条",
        )
        await db.commit()

    return {"message": "导入完成", "imported": imported, "skipped": skipped, "errors": errors[:50]}


@router.get("/export")
async def export_assets(
    keyword: str | None = Query(default=None, max_length=100),
    category_id: int | None = Query(default=None),
    status: str | None = Query(default=None),
    department_id: int | None = Query(default=None),
    region: str | None = Query(default=None, max_length=100),
    assigned_to: int | None = Query(default=None),
    missing: str | None = Query(default=None, max_length=40),
    idle_days: int | None = Query(default=None, ge=1, le=3650),
    db: AsyncSession = Depends(get_db),
    ctx: PermissionContext = Depends(get_permission_context),
) -> StreamingResponse:
    clauses = _filters(keyword, category_id, status, department_id, region)
    if assigned_to is not None:
        clauses.append(Asset.assigned_to == assigned_to)
    if missing:
        clauses.extend(_missing_clause(missing))
    if idle_days is not None:
        clauses.extend(_idle_clauses(idle_days))
    scope = await asset_scope_condition(db, ctx)
    if scope is not None:
        clauses.append(scope)

    categories = {c.id: c.name for c in (await db.execute(select(Category))).scalars().all()}
    suppliers = {s.id: s.name for s in (await db.execute(select(Supplier))).scalars().all()}
    departments = {d.id: d.name for d in (await db.execute(select(Department))).scalars().all()}
    user_names = {
        u.id: (u.full_name or u.username)
        for u in (await db.execute(select(User))).scalars().all()
    }

    async def rows() -> AsyncIterator[str]:
        """Stream the CSV in keyset-ordered chunks.

        The generator owns its own session: the request session may already be
        closed by the time the response body starts streaming.
        """
        buffer = io.StringIO()
        writer = csv.writer(buffer)
        writer.writerow(_CSV_HEADER)
        yield "\ufeff" + buffer.getvalue()
        buffer.seek(0)
        buffer.truncate(0)

        async with AsyncSessionLocal() as session:
            last_id = 0
            while True:
                chunk = (
                    await session.execute(
                        select(Asset)
                        .where(*clauses, Asset.id > last_id)
                        .order_by(Asset.id)
                        .limit(500)
                    )
                ).scalars().all()
                if not chunk:
                    break
                for asset in chunk:
                    writer.writerow([
                        asset.asset_code,
                        asset.name,
                        asset.serial_number or "",
                        categories.get(asset.category_id, ""),
                        suppliers.get(asset.supplier_id, ""),
                        departments.get(asset.department_id, ""),
                        user_names.get(asset.assigned_to, "") if asset.assigned_to else "",
                        asset.status.value,
                        asset.purchase_date.isoformat() if asset.purchase_date else "",
                        f"{asset.purchase_price:.2f}" if asset.purchase_price is not None else "",
                        asset.warranty_expire_date.isoformat() if asset.warranty_expire_date else "",
                        asset.description or "",
                        asset.specs or "",
                        asset.region or "",
                        asset.brand or "",
                        asset.model or "",
                        asset.location or "",
                        asset.importance_level or "",
                        asset.depreciation_years or "",
                        asset.depreciation_method or "",
                        f"{asset.salvage_rate:.2f}" if asset.salvage_rate is not None else "",
                    ])
                last_id = chunk[-1].id
                yield buffer.getvalue()
                buffer.seek(0)
                buffer.truncate(0)

    filename = f"assets_{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')}.csv"
    return StreamingResponse(
        rows(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/{asset_id}")
async def get_asset(
    asset_id: int,
    db: AsyncSession = Depends(get_db),
    ctx: PermissionContext = Depends(get_permission_context),
) -> dict:
    result = await db.execute(
        select(Asset).options(joinedload(Asset.assigned_to_user)).where(Asset.id == asset_id)
    )
    asset = result.unique().scalar_one_or_none()
    if asset is None:
        raise HTTPException(status_code=404, detail="资产不存在")
    await ensure_asset_visible(db, ctx, asset)

    payload = AssetResponse.model_validate(asset).model_dump()
    user = asset.assigned_to_user
    payload["assigned_user_name"] = (user.full_name or user.username) if user else None
    # Same display names as the list endpoint, resolved from the row itself.
    names = await load_reference_names(db, [asset])
    payload["department_name"] = names.departments.get(asset.department_id) if asset.department_id else None
    payload["category_name"] = names.categories.get(asset.category_id) if asset.category_id else None
    payload["supplier_name"] = names.suppliers.get(asset.supplier_id) if asset.supplier_id else None
    return payload


@router.post("", response_model=AssetResponse, status_code=201)
async def create_asset(
    asset_in: AssetCreate,
    db: AsyncSession = Depends(get_db),
    actor: User = Depends(get_current_active_user),
    ctx: PermissionContext = Depends(get_permission_context),
) -> AssetResponse:
    await _validate_references(
        db,
        category_id=asset_in.category_id,
        supplier_id=asset_in.supplier_id,
        department_id=asset_in.department_id,
        assigned_to=asset_in.assigned_to,
    )
    if asset_in.status == AssetStatus.SCRAPPED:
        raise HTTPException(status_code=400, detail="新建资产不能直接为已报废状态，请通过报废处置流程办理")
    await _assert_department_allowed(db, ctx, asset_in.department_id)
    await _assert_unique(db, asset_code=asset_in.asset_code, serial_number=asset_in.serial_number)

    asset = Asset(**asset_in.model_dump())
    db.add(asset)
    await db.flush()
    await log_action(
        db,
        biz_type="assets",
        biz_id=asset.id,
        action="CREATE",
        actor=actor,
        after=snapshot(asset, _ASSET_FIELDS),
        asset_code=asset.asset_code,
        summary=f"创建资产：{asset.name}",
    )
    await db.commit()
    await db.refresh(asset)
    return AssetResponse.model_validate(asset)


@router.put("/{asset_id}", response_model=AssetResponse)
async def update_asset(
    asset_id: int,
    asset_in: AssetUpdate,
    db: AsyncSession = Depends(get_db),
    actor: User = Depends(get_current_active_user),
    ctx: PermissionContext = Depends(get_permission_context),
) -> AssetResponse:
    asset = await _get_asset_or_404(db, asset_id)
    await ensure_asset_visible(db, ctx, asset)

    changes = asset_in.model_dump(exclude_unset=True)
    # `status: null` in the body means "no change" — status is NOT NULL in the DB.
    if "status" in changes and changes["status"] is None:
        changes.pop("status")
    await _validate_references(
        db,
        category_id=changes.get("category_id"),
        supplier_id=changes.get("supplier_id"),
        department_id=changes.get("department_id"),
        assigned_to=changes.get("assigned_to"),
    )
    if "department_id" in changes:
        await _assert_department_allowed(db, ctx, changes["department_id"])
    await _assert_unique(
        db,
        asset_code=changes.get("asset_code"),
        serial_number=changes.get("serial_number"),
        exclude_id=asset.id,
    )
    new_status = changes.get("status")
    if new_status is not None and new_status != asset.status:
        # Manual status edits must respect the state machine (scrapped is unreachable here).
        ensure_transition(asset.status, new_status)

    before = snapshot(asset, _ASSET_FIELDS)
    for key, value in changes.items():
        setattr(asset, key, value)

    await log_action(
        db,
        biz_type="assets",
        biz_id=asset.id,
        action="UPDATE",
        actor=actor,
        before=before,
        after=snapshot(asset, _ASSET_FIELDS),
        asset_code=asset.asset_code,
        summary=f"更新资产：{asset.name}",
    )
    await db.commit()
    await db.refresh(asset)
    return AssetResponse.model_validate(asset)


@router.delete("/{asset_id}")
async def delete_asset(
    asset_id: int,
    db: AsyncSession = Depends(get_db),
    actor: User = Depends(get_current_active_user),
    ctx: PermissionContext = Depends(get_permission_context),
) -> dict:
    asset = await _get_asset_or_404(db, asset_id)
    await ensure_asset_visible(db, ctx, asset)
    if asset.deleted_at is not None:
        raise HTTPException(status_code=404, detail="资产不存在")

    before = snapshot(asset, _ASSET_FIELDS)
    asset.deleted_at = _now()
    await log_action(
        db,
        biz_type="assets",
        biz_id=asset.id,
        action="DELETE",
        actor=actor,
        before=before,
        after=snapshot(asset, _ASSET_FIELDS),
        asset_code=asset.asset_code,
        summary=f"删除资产（软删除）：{asset.name}",
    )
    await db.commit()
    return {"message": "删除成功"}


@router.post("/batch-delete")
async def batch_delete_assets(
    payload: AssetBatchRequest,
    db: AsyncSession = Depends(get_db),
    actor: User = Depends(get_current_active_user),
    ctx: PermissionContext = Depends(get_permission_context),
) -> dict:
    asset_ids = list(dict.fromkeys(payload.asset_ids))  # de-duplicate
    assets = (
        await db.execute(select(Asset).where(Asset.id.in_(asset_ids)))
    ).scalars().all()

    found = {a.id for a in assets}
    missing = [i for i in asset_ids if i not in found]
    if missing:
        raise HTTPException(status_code=404, detail=f"部分资产不存在：{missing}")

    for asset in assets:
        await ensure_asset_visible(db, ctx, asset)
        if asset.deleted_at is not None:
            raise HTTPException(status_code=404, detail=f"资产 {asset.asset_code} 已被删除")

    now = _now()
    for asset in assets:
        asset.deleted_at = now

    await log_action(
        db,
        biz_type="assets",
        biz_id=None,
        action="BATCH_DELETE",
        actor=actor,
        after={"asset_ids": asset_ids},
        summary=f"批量删除资产 {len(asset_ids)} 条",
    )
    await db.commit()
    return {"message": f"成功删除 {len(asset_ids)} 条资产", "deleted": len(asset_ids)}


@router.post("/batch-transfer")
async def batch_transfer_assets(
    payload: AssetBatchTransferRequest,
    db: AsyncSession = Depends(get_db),
    actor: User = Depends(get_current_active_user),
    ctx: PermissionContext = Depends(get_permission_context),
) -> dict:
    if payload.to_department_id is None and payload.to_user_id is None:
        raise HTTPException(status_code=400, detail="请指定目标部门或目标使用人")

    await _validate_references(
        db, department_id=payload.to_department_id, assigned_to=payload.to_user_id
    )
    await _assert_department_allowed(db, ctx, payload.to_department_id)

    asset_ids = list(dict.fromkeys(payload.asset_ids))
    assets = (
        await db.execute(select(Asset).where(Asset.id.in_(asset_ids)))
    ).scalars().all()

    found = {a.id for a in assets}
    missing = [i for i in asset_ids if i not in found]
    if missing:
        raise HTTPException(status_code=404, detail=f"部分资产不存在：{missing}")

    for asset in assets:
        await ensure_asset_visible(db, ctx, asset)
        if asset.deleted_at is not None:
            raise HTTPException(status_code=404, detail=f"资产 {asset.asset_code} 已被删除")

    for asset in assets:
        db.add(
            AssetTransferLog(
                asset_id=asset.id,
                from_user_id=asset.assigned_to,
                to_user_id=payload.to_user_id,
                from_department_id=asset.department_id,
                to_department_id=payload.to_department_id,
                transfer_type="transfer",
                reason=payload.reason,
                operator_id=actor.id,
            )
        )
        asset.assigned_to = payload.to_user_id
        if payload.to_department_id is not None:
            asset.department_id = payload.to_department_id

    await log_action(
        db,
        biz_type="assets",
        biz_id=None,
        action="BATCH_TRANSFER",
        actor=actor,
        after={
            "asset_ids": asset_ids,
            "to_user_id": payload.to_user_id,
            "to_department_id": payload.to_department_id,
        },
        summary=f"批量转移资产 {len(asset_ids)} 条",
    )
    await db.commit()
    return {"message": f"成功转移 {len(asset_ids)} 条资产", "transferred": len(asset_ids)}
