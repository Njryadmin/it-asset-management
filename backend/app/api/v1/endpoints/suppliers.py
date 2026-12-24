"""Supplier endpoints.

Same conventions as the category endpoints: deterministic ordering with a real
total, savepoint-per-row CSV import, streamed CSV export, an audit entry on
every mutation and a 409 instead of a foreign-key 500 when a row is still
referenced.
"""
from __future__ import annotations

import csv
import io
from collections.abc import AsyncIterator
from datetime import datetime

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from fastapi.responses import StreamingResponse
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import get_current_active_user
from app.core.database import AsyncSessionLocal, get_db
from app.models import Asset, PurchaseRequest, Supplier, User
from app.schemas.schemas import SupplierCreate, SupplierUpdate
from app.services.audit_service import log_action, snapshot

router = APIRouter(prefix="/suppliers", tags=["供应商管理"])

_BIZ_TYPE = "suppliers"
_SNAPSHOT_FIELDS = [
    "name",
    "code",
    "contact_person",
    "phone",
    "email",
    "address",
    "description",
    "is_active",
]
_EXPORT_BATCH_SIZE = 500
_IMPORT_MAX_ERRORS = 50


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #
async def _get_supplier(db: AsyncSession, supplier_id: int) -> Supplier:
    supplier = await db.scalar(select(Supplier).where(Supplier.id == supplier_id))
    if supplier is None:
        raise HTTPException(status_code=404, detail="供应商不存在")
    return supplier


async def _count_references(db: AsyncSession, supplier_id: int) -> tuple[int, int]:
    """Assets (soft-deleted included) and purchase requests referencing the row."""
    assets_result = await db.execute(
        select(func.count(Asset.id)).where(Asset.supplier_id == supplier_id),
        execution_options={"include_deleted": True},
    )
    asset_count = int(assets_result.scalar_one() or 0)
    request_count = int(
        await db.scalar(
            select(func.count(PurchaseRequest.id)).where(
                PurchaseRequest.supplier_id == supplier_id
            )
        )
        or 0
    )
    return asset_count, request_count


# --------------------------------------------------------------------------- #
# Endpoints
# --------------------------------------------------------------------------- #
@router.get("")
async def list_suppliers(
    keyword: str | None = Query(None, description="搜索关键词"),
    is_active: bool | None = Query(None, description="是否启用"),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    conditions = []
    if keyword:
        pattern = f"%{keyword}%"
        conditions.append(
            or_(
                Supplier.name.ilike(pattern),
                Supplier.code.ilike(pattern),
                Supplier.contact_person.ilike(pattern),
            )
        )
    if is_active is not None:
        conditions.append(Supplier.is_active == is_active)

    total = int(await db.scalar(select(func.count(Supplier.id)).where(*conditions)) or 0)
    result = await db.execute(
        select(Supplier)
        .where(*conditions)
        .order_by(Supplier.id)
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    return {"total": total, "items": result.scalars().all()}


# IMPORTANT: /export, /template and /import must stay above /{supplier_id},
# otherwise FastAPI matches them as {supplier_id}.
@router.get("/export")
async def export_suppliers(current_user: User = Depends(get_current_active_user)):
    """导出所有供应商为CSV（分批流式输出）"""
    filename = f"suppliers_{datetime.now().strftime('%Y%m%d_%H%M%S')}.csv"
    return StreamingResponse(
        _stream_suppliers_csv(),
        media_type="text/csv; charset=utf-8-sig",
        headers={"Content-Disposition": f"attachment; filename={filename}"},
    )


async def _stream_suppliers_csv() -> AsyncIterator[str]:
    # The request-scoped session is closed before a streaming body is sent.
    async with AsyncSessionLocal() as session:
        buffer = io.StringIO()
        buffer.write("\ufeff")
        writer = csv.writer(buffer)
        writer.writerow(
            ["供应商名称", "编码", "联系人", "电话", "邮箱", "地址", "描述", "状态", "创建时间"]
        )
        yield buffer.getvalue()

        last_id = 0
        while True:
            batch = (
                await session.execute(
                    select(Supplier)
                    .where(Supplier.id > last_id)
                    .order_by(Supplier.id)
                    .limit(_EXPORT_BATCH_SIZE)
                )
            ).scalars().all()
            if not batch:
                break

            buffer.seek(0)
            buffer.truncate(0)
            for sup in batch:
                writer.writerow(
                    [
                        sup.name,
                        sup.code or "",
                        sup.contact_person or "",
                        sup.phone or "",
                        sup.email or "",
                        sup.address or "",
                        sup.description or "",
                        "启用" if sup.is_active else "禁用",
                        sup.created_at.strftime("%Y-%m-%d %H:%M:%S") if sup.created_at else "",
                    ]
                )
            yield buffer.getvalue()
            last_id = batch[-1].id


@router.get("/template")
async def download_supplier_template(current_user: User = Depends(get_current_active_user)):
    """下载供应商导入模板"""
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["供应商名称", "编码", "联系人", "电话", "邮箱", "地址", "描述", "状态"])
    writer.writerow(
        ["示例供应商", "SUP001", "张三", "13800138000", "example@example.com", "示例地址", "示例描述", "启用"]
    )
    return StreamingResponse(
        iter(["\ufeff" + output.getvalue()]),
        media_type="text/csv; charset=utf-8-sig",
        headers={"Content-Disposition": "attachment; filename=supplier_template.csv"},
    )


@router.post("/import")
async def import_suppliers(
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """批量导入供应商(CSV格式)"""
    if not file.filename or not file.filename.lower().endswith(".csv"):
        raise HTTPException(status_code=400, detail="仅支持CSV文件")

    content = await file.read()
    try:
        decoded_content = content.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise HTTPException(
            status_code=400, detail="文件编码错误，请使用 UTF-8 编码的 CSV"
        ) from exc

    existing_codes = await db.execute(select(Supplier.code).where(Supplier.code.isnot(None)))
    known_codes: set[str] = {row[0] for row in existing_codes.all()}

    imported = 0
    skipped = 0
    errors: list[str] = []

    reader = csv.DictReader(io.StringIO(decoded_content))
    for row_num, row in enumerate(reader, start=2):
        name = (row.get("供应商名称") or "").strip()
        if not name:
            errors.append(f"第{row_num}行: 缺少必填字段(供应商名称)")
            skipped += 1
            continue

        code = (row.get("编码") or "").strip() or None
        if code and code in known_codes:
            errors.append(f"第{row_num}行: 编码 {code} 已存在，已跳过")
            skipped += 1
            continue

        status_val = (row.get("状态") or "").strip()
        supplier = Supplier(
            name=name,
            code=code,
            contact_person=(row.get("联系人") or "").strip() or None,
            phone=(row.get("电话") or "").strip() or None,
            email=(row.get("邮箱") or "").strip() or None,
            address=(row.get("地址") or "").strip() or None,
            description=(row.get("描述") or "").strip() or None,
            is_active=status_val != "禁用",
        )
        try:
            async with db.begin_nested():  # savepoint: a bad row cannot poison the batch
                db.add(supplier)
                await db.flush()
        except IntegrityError:
            errors.append(f"第{row_num}行: 编码 {code} 与现有数据冲突，已跳过")
            skipped += 1
            continue

        if code:
            known_codes.add(code)
        imported += 1

    await log_action(
        db,
        biz_type=_BIZ_TYPE,
        biz_id=None,
        action="IMPORT",
        actor=current_user,
        before=None,
        after={"imported": imported, "skipped": skipped},
        summary=f"CSV 导入供应商：成功 {imported} 条，跳过 {skipped} 条",
    )
    await db.commit()

    return {
        "message": "导入完成",
        "imported": imported,
        "skipped": skipped,
        "errors": errors[:_IMPORT_MAX_ERRORS],
    }


@router.post("/{supplier_id}/toggle-status")
async def toggle_supplier_status(
    supplier_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """切换供应商启用/禁用状态"""
    supplier = await _get_supplier(db, supplier_id)
    before = snapshot(supplier, ["is_active"])
    supplier.is_active = not supplier.is_active
    await db.flush()

    await log_action(
        db,
        biz_type=_BIZ_TYPE,
        biz_id=supplier.id,
        action="TOGGLE",
        actor=current_user,
        before=before,
        after=snapshot(supplier, ["is_active"]),
        summary=f"切换供应商状态：{supplier.name} → {'启用' if supplier.is_active else '禁用'}",
    )
    await db.commit()
    await db.refresh(supplier)
    return {"message": "状态切换成功", "is_active": supplier.is_active}


@router.get("/{supplier_id}")
async def get_supplier(
    supplier_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    return await _get_supplier(db, supplier_id)


@router.post("")
async def create_supplier(
    supplier_in: SupplierCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    if supplier_in.code:
        conflict = await db.scalar(select(Supplier.id).where(Supplier.code == supplier_in.code))
        if conflict is not None:
            raise HTTPException(status_code=400, detail="供应商代码已存在")

    supplier = Supplier(**supplier_in.model_dump())
    db.add(supplier)
    await db.flush()
    await log_action(
        db,
        biz_type=_BIZ_TYPE,
        biz_id=supplier.id,
        action="CREATE",
        actor=current_user,
        before=None,
        after=snapshot(supplier, _SNAPSHOT_FIELDS),
        summary=f"新增供应商：{supplier.name}",
    )
    await db.commit()
    await db.refresh(supplier)
    return supplier


@router.put("/{supplier_id}")
async def update_supplier(
    supplier_id: int,
    supplier_in: SupplierUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    supplier = await _get_supplier(db, supplier_id)
    data = supplier_in.model_dump(exclude_unset=True)

    new_code = data.get("code")
    if new_code:
        conflict = await db.scalar(
            select(Supplier.id).where(Supplier.code == new_code, Supplier.id != supplier_id)
        )
        if conflict is not None:
            raise HTTPException(status_code=400, detail="供应商代码已存在")

    before = snapshot(supplier, _SNAPSHOT_FIELDS)
    for key, value in data.items():
        setattr(supplier, key, value)
    await db.flush()

    await log_action(
        db,
        biz_type=_BIZ_TYPE,
        biz_id=supplier.id,
        action="UPDATE",
        actor=current_user,
        before=before,
        after=snapshot(supplier, _SNAPSHOT_FIELDS),
        summary=f"修改供应商：{supplier.name}",
    )
    await db.commit()
    await db.refresh(supplier)
    return supplier


@router.delete("/{supplier_id}")
async def delete_supplier(
    supplier_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    supplier = await _get_supplier(db, supplier_id)

    asset_count, request_count = await _count_references(db, supplier_id)
    blockers = []
    if asset_count:
        blockers.append(f"{asset_count} 个资产")
    if request_count:
        blockers.append(f"{request_count} 条采购申请")
    if blockers:
        raise HTTPException(
            status_code=409,
            detail=f"该供应商仍被 {'、'.join(blockers)} 引用，无法删除",
        )

    before = snapshot(supplier, _SNAPSHOT_FIELDS)
    await db.delete(supplier)
    await log_action(
        db,
        biz_type=_BIZ_TYPE,
        biz_id=supplier_id,
        action="DELETE",
        actor=current_user,
        before=before,
        after=None,
        summary=f"删除供应商：{supplier.name}",
    )
    await db.commit()
    return {"message": "删除成功"}
