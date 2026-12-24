"""Category endpoints.

Design notes
------------
* The tree is loaded with one recursive CTE that uses UNION (distinct) instead
  of UNION ALL: a `parent_id` cycle can never grow the result set, so the query
  always terminates and returns only nodes reachable from a real root.
* CSV export streams fixed-size batches through its own session, because the
  request-scoped session is closed before a streaming response is sent.
* CSV import flushes every row inside a savepoint so one rejected row is
  reported back per line instead of aborting (or silently swallowing) the batch.
"""
from __future__ import annotations

import csv
import io
from collections.abc import AsyncIterator
from datetime import datetime

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from fastapi.responses import StreamingResponse
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import get_current_active_user
from app.core.database import AsyncSessionLocal, get_db
from app.models import Asset, Category, PurchaseRequest, User
from app.schemas.schemas import CategoryCreate, CategoryUpdate
from app.services.audit_service import log_action, snapshot

router = APIRouter(prefix="/categories", tags=["分类管理"])

_BIZ_TYPE = "categories"
_SNAPSHOT_FIELDS = ["name", "code", "parent_id", "description"]
_EXPORT_BATCH_SIZE = 500
_IMPORT_MAX_ERRORS = 50


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #
async def _get_category(db: AsyncSession, category_id: int) -> Category:
    category = await db.scalar(select(Category).where(Category.id == category_id))
    if category is None:
        raise HTTPException(status_code=404, detail="分类不存在")
    return category


async def _ensure_parent_exists(db: AsyncSession, parent_id: int) -> None:
    exists = await db.scalar(select(Category.id).where(Category.id == parent_id))
    if exists is None:
        raise HTTPException(status_code=404, detail="上级分类不存在")


async def _descendant_ids(db: AsyncSession, category_id: int) -> set[int]:
    """Ids of the node itself plus all descendants (cycle-safe recursive UNION)."""
    base = (
        select(Category.id)
        .where(Category.id == category_id)
        .cte(name="category_descendants", recursive=True)
    )
    tree = base.union(select(Category.id).join(base, Category.parent_id == base.c.id))
    rows = await db.execute(select(tree.c.id))
    return {row[0] for row in rows.all()}


def _node(category: Category) -> dict:
    return {
        "id": category.id,
        "name": category.name,
        "code": category.code,
        "parent_id": category.parent_id,
        "description": category.description,
        "created_at": category.created_at,
        "children": [],
    }


async def _load_tree(db: AsyncSession) -> list[dict]:
    """Load the whole tree in one query, then assemble it in memory."""
    base = (
        select(Category.id, Category.parent_id)
        .where(Category.parent_id.is_(None))
        .cte(name="category_tree", recursive=True)
    )
    tree = base.union(
        select(Category.id, Category.parent_id).join(base, Category.parent_id == base.c.id)
    )
    rows = (
        await db.execute(
            select(Category)
            .join(tree, Category.id == tree.c.id)
            .order_by(Category.parent_id.nullsfirst(), Category.id)
        )
    ).scalars().all()

    nodes = {category.id: _node(category) for category in rows}
    roots: list[dict] = []
    for category in rows:
        node = nodes[category.id]
        parent = nodes.get(category.parent_id) if category.parent_id is not None else None
        # Orphans (a parent outside the result set) become roots instead of
        # disappearing; a node can never be its own parent here because the CTE
        # only reaches nodes whose parent chain ends at a NULL parent_id.
        if parent is None or parent is node:
            roots.append(node)
        else:
            parent["children"].append(node)
    return roots


async def _count_references(db: AsyncSession, category_id: int) -> tuple[int, int]:
    """Assets (soft-deleted included) and purchase requests pointing at the row."""
    assets_result = await db.execute(
        select(func.count(Asset.id)).where(Asset.category_id == category_id),
        execution_options={"include_deleted": True},
    )
    asset_count = int(assets_result.scalar_one() or 0)
    request_count = int(
        await db.scalar(
            select(func.count(PurchaseRequest.id)).where(
                PurchaseRequest.category_id == category_id
            )
        )
        or 0
    )
    return asset_count, request_count


def _csv_cell(value: object) -> str:
    return "" if value is None else str(value)


# --------------------------------------------------------------------------- #
# Endpoints
# --------------------------------------------------------------------------- #
@router.get("")
async def list_categories(
    keyword: str | None = Query(None, description="搜索关键词"),
    parent_id: int | None = Query(None, description="父分类ID"),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    conditions = []
    if keyword:
        conditions.append(Category.name.ilike(f"%{keyword}%"))
    if parent_id is not None:
        conditions.append(Category.parent_id == parent_id)

    total = int(await db.scalar(select(func.count(Category.id)).where(*conditions)) or 0)
    result = await db.execute(
        select(Category)
        .where(*conditions)
        .order_by(Category.id)
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    return {"total": total, "items": result.scalars().all()}


@router.get("/tree")
async def get_category_tree(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """获取分类树形结构"""
    return await _load_tree(db)


# IMPORTANT: /export, /template and /import must stay above /{category_id},
# otherwise FastAPI matches them as {category_id}.
@router.get("/export")
async def export_categories(current_user: User = Depends(get_current_active_user)):
    """导出所有分类为CSV（分批流式输出）"""
    filename = f"categories_{datetime.now().strftime('%Y%m%d_%H%M%S')}.csv"
    return StreamingResponse(
        _stream_categories_csv(),
        media_type="text/csv; charset=utf-8-sig",
        headers={"Content-Disposition": f"attachment; filename={filename}"},
    )


async def _stream_categories_csv() -> AsyncIterator[str]:
    # The request-scoped session is already closed when the body is streamed,
    # so the export owns a short-lived session of its own.
    async with AsyncSessionLocal() as session:
        buffer = io.StringIO()
        buffer.write("\ufeff")
        writer = csv.writer(buffer)
        writer.writerow(["分类名称", "编码", "上级分类名称", "描述", "创建时间"])
        yield buffer.getvalue()

        last_id = 0
        while True:
            batch = (
                await session.execute(
                    select(Category)
                    .where(Category.id > last_id)
                    .order_by(Category.id)
                    .limit(_EXPORT_BATCH_SIZE)
                )
            ).scalars().all()
            if not batch:
                break

            parent_ids = {cat.parent_id for cat in batch if cat.parent_id}
            parent_names: dict[int, str] = {}
            if parent_ids:
                parent_rows = await session.execute(
                    select(Category.id, Category.name).where(Category.id.in_(parent_ids))
                )
                parent_names = {row[0]: row[1] for row in parent_rows.all()}

            buffer.seek(0)
            buffer.truncate(0)
            for cat in batch:
                writer.writerow(
                    [
                        cat.name,
                        cat.code or "",
                        parent_names.get(cat.parent_id, "") if cat.parent_id else "",
                        cat.description or "",
                        cat.created_at.strftime("%Y-%m-%d %H:%M:%S") if cat.created_at else "",
                    ]
                )
            yield buffer.getvalue()
            last_id = batch[-1].id


@router.get("/template")
async def download_category_template(current_user: User = Depends(get_current_active_user)):
    """下载分类导入模板"""
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["分类名称", "编码", "上级分类名称", "描述"])
    writer.writerow(["电脑设备", "PC", "", "示例描述（上级分类名称留空表示顶级分类）"])
    writer.writerow(["笔记本电脑", "PC-LAPTOP", "电脑设备", "示例子分类"])
    return StreamingResponse(
        iter(["\ufeff" + output.getvalue()]),
        media_type="text/csv; charset=utf-8-sig",
        headers={"Content-Disposition": "attachment; filename=category_template.csv"},
    )


@router.post("/import")
async def import_categories(
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """批量导入分类(CSV格式)"""
    if not file.filename or not file.filename.lower().endswith(".csv"):
        raise HTTPException(status_code=400, detail="仅支持CSV文件")

    content = await file.read()
    try:
        decoded_content = content.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise HTTPException(
            status_code=400, detail="文件编码错误，请使用 UTF-8 编码的 CSV"
        ) from exc

    existing = (await db.execute(select(Category.id, Category.name, Category.code))).all()
    name_to_id: dict[str, int] = {row.name: row.id for row in existing if row.name}
    known_codes: set[str] = {row.code for row in existing if row.code}

    imported = 0
    skipped = 0
    errors: list[str] = []

    # ---- pass 1: create every row (parent_id left empty) and flush per row ----
    pending: list[tuple[int, Category, str | None]] = []
    reader = csv.DictReader(io.StringIO(decoded_content))
    for row_num, row in enumerate(reader, start=2):
        name = (row.get("分类名称") or "").strip()
        if not name:
            errors.append(f"第{row_num}行: 缺少必填字段(分类名称)")
            skipped += 1
            continue

        code = (row.get("编码") or "").strip() or None
        if code and code in known_codes:
            errors.append(f"第{row_num}行: 编码 {code} 已存在，已跳过")
            skipped += 1
            continue

        category = Category(
            name=name,
            code=code,
            parent_id=None,
            description=(row.get("描述") or "").strip() or None,
        )
        try:
            async with db.begin_nested():  # savepoint: a bad row cannot poison the batch
                db.add(category)
                await db.flush()  # assigns category.id
        except IntegrityError:
            errors.append(f"第{row_num}行: 编码 {code} 与现有数据冲突，已跳过")
            skipped += 1
            continue

        if code:
            known_codes.add(code)
        # Within one file the most recent row wins for a duplicated name; rows
        # that were already in the database keep pointing at the existing row.
        name_to_id[name] = category.id
        pending.append((row_num, category, (row.get("上级分类名称") or "").strip() or None))
        imported += 1

    # ---- pass 2: resolve parent names now that every row has an id ----
    entries: list[dict] = []
    for row_num, category, parent_name in pending:
        entry = {
            "row_num": row_num,
            "category": category,
            "parent_id": None,
            "error": None,
        }
        if parent_name:
            parent_id = name_to_id.get(parent_name)
            if parent_id is None:
                entry["error"] = f"第{row_num}行: 未找到上级分类'{parent_name}'，已跳过"
            elif parent_id == category.id:
                entry["error"] = f"第{row_num}行: 上级分类不能是自身，已跳过"
            else:
                entry["parent_id"] = parent_id
        entries.append(entry)

    # A row whose parent is rejected cannot be kept either. Each round rejects
    # at least one row, so the loop is bounded by the row count (cycles included).
    rejected: set[int] = set()
    for _ in range(len(entries) + 1):
        newly = [
            entry
            for entry in entries
            if entry["category"].id not in rejected
            and (
                entry["error"] is not None
                or (entry["parent_id"] is not None and entry["parent_id"] in rejected)
            )
        ]
        if not newly:
            break
        for entry in newly:
            rejected.add(entry["category"].id)
            if entry["error"] is None:
                entry["error"] = f"第{entry['row_num']}行: 上级分类未能导入，已跳过"

    for entry in entries:
        category = entry["category"]
        if category.id in rejected:
            errors.append(entry["error"])
            skipped += 1
            imported -= 1
            await db.delete(category)  # still has parent_id=None, so no FK is violated
        elif entry["parent_id"] is not None:
            category.parent_id = entry["parent_id"]

    await log_action(
        db,
        biz_type=_BIZ_TYPE,
        biz_id=None,
        action="IMPORT",
        actor=current_user,
        before=None,
        after={"imported": imported, "skipped": skipped},
        summary=f"CSV 导入分类：成功 {imported} 条，跳过 {skipped} 条",
    )
    await db.commit()

    return {
        "message": "导入完成",
        "imported": imported,
        "skipped": skipped,
        "errors": errors[:_IMPORT_MAX_ERRORS],
    }


@router.get("/{category_id}")
async def get_category(
    category_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    return await _get_category(db, category_id)


@router.post("")
async def create_category(
    category_in: CategoryCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    if category_in.parent_id is not None:
        await _ensure_parent_exists(db, category_in.parent_id)

    if category_in.code:
        conflict = await db.scalar(select(Category.id).where(Category.code == category_in.code))
        if conflict is not None:
            raise HTTPException(status_code=400, detail="分类代码已存在")

    category = Category(**category_in.model_dump())
    db.add(category)
    await db.flush()
    await log_action(
        db,
        biz_type=_BIZ_TYPE,
        biz_id=category.id,
        action="CREATE",
        actor=current_user,
        before=None,
        after=snapshot(category, _SNAPSHOT_FIELDS),
        summary=f"新增分类：{category.name}",
    )
    await db.commit()
    await db.refresh(category)
    return category


@router.put("/{category_id}")
async def update_category(
    category_id: int,
    category_in: CategoryUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    category = await _get_category(db, category_id)
    data = category_in.model_dump(exclude_unset=True)

    new_code = data.get("code")
    if new_code:
        conflict = await db.scalar(
            select(Category.id).where(Category.code == new_code, Category.id != category_id)
        )
        if conflict is not None:
            raise HTTPException(status_code=400, detail="分类代码已存在")

    new_parent_id = data.get("parent_id")
    if new_parent_id is not None:
        await _ensure_parent_exists(db, new_parent_id)
        if new_parent_id == category_id:
            raise HTTPException(status_code=400, detail="上级分类不能是自身")
        if new_parent_id in await _descendant_ids(db, category_id):
            raise HTTPException(status_code=400, detail="上级分类不能是该分类的下级分类")

    before = snapshot(category, _SNAPSHOT_FIELDS)
    for key, value in data.items():
        setattr(category, key, value)
    await db.flush()

    await log_action(
        db,
        biz_type=_BIZ_TYPE,
        biz_id=category.id,
        action="UPDATE",
        actor=current_user,
        before=before,
        after=snapshot(category, _SNAPSHOT_FIELDS),
        summary=f"修改分类：{category.name}",
    )
    await db.commit()
    await db.refresh(category)
    return category


@router.delete("/{category_id}")
async def delete_category(
    category_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    category = await _get_category(db, category_id)

    child_count = int(
        await db.scalar(select(func.count(Category.id)).where(Category.parent_id == category_id))
        or 0
    )
    if child_count:
        raise HTTPException(
            status_code=409, detail=f"该分类下仍有 {child_count} 个子分类，无法删除"
        )

    asset_count, request_count = await _count_references(db, category_id)
    blockers = []
    if asset_count:
        blockers.append(f"{asset_count} 个资产")
    if request_count:
        blockers.append(f"{request_count} 条采购申请")
    if blockers:
        raise HTTPException(
            status_code=409,
            detail=f"该分类仍被 {'、'.join(blockers)} 引用，无法删除",
        )

    before = snapshot(category, _SNAPSHOT_FIELDS)
    await db.delete(category)
    await log_action(
        db,
        biz_type=_BIZ_TYPE,
        biz_id=category_id,
        action="DELETE",
        actor=current_user,
        before=before,
        after=None,
        summary=f"删除分类：{category.name}",
    )
    await db.commit()
    return {"message": "删除成功"}
