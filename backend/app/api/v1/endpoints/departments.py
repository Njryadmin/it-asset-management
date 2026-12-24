"""Department endpoints.

The tree uses one cycle-safe recursive CTE (UNION instead of UNION ALL), the
CSV export streams in batches, and the CSV import flushes each row inside a
savepoint and resolves `上级部门名称` in a second pass so nested rows are kept.
`/template` and `/import` are declared before `/{department_id}` so they are not
swallowed by the int path parameter.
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
from app.models import Asset, AssetTransferLog, Department, User, UserRole
from app.schemas.schemas import DepartmentCreate, DepartmentUpdate
from app.services.audit_service import log_action, snapshot

router = APIRouter(prefix="/departments", tags=["部门管理"])

_BIZ_TYPE = "departments"
_SNAPSHOT_FIELDS = ["name", "code", "parent_id", "description"]
_EXPORT_BATCH_SIZE = 500
_IMPORT_MAX_ERRORS = 50

# key -> (中文表头, 取值函数)
_FIELD_CONFIG = {
    "name": ("部门名称", lambda dept: dept.name or ""),
    "code": ("编码", lambda dept: dept.code or ""),
    "parent": ("上级部门名称", None),  # resolved from the parent lookup
    "description": ("描述", lambda dept: dept.description or ""),
    "created_at": (
        "创建时间",
        lambda dept: dept.created_at.strftime("%Y-%m-%d %H:%M:%S") if dept.created_at else "",
    ),
}
_ALL_FIELDS = ["name", "code", "parent", "description", "created_at"]


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #
async def _get_department(db: AsyncSession, department_id: int) -> Department:
    department = await db.scalar(select(Department).where(Department.id == department_id))
    if department is None:
        raise HTTPException(status_code=404, detail="部门不存在")
    return department


async def _ensure_parent_exists(db: AsyncSession, parent_id: int) -> None:
    exists = await db.scalar(select(Department.id).where(Department.id == parent_id))
    if exists is None:
        raise HTTPException(status_code=404, detail="上级部门不存在")


async def _descendant_ids(db: AsyncSession, department_id: int) -> set[int]:
    """Ids of the node itself plus all descendants (cycle-safe recursive UNION)."""
    base = (
        select(Department.id)
        .where(Department.id == department_id)
        .cte(name="department_descendants", recursive=True)
    )
    tree = base.union(select(Department.id).join(base, Department.parent_id == base.c.id))
    rows = await db.execute(select(tree.c.id))
    return {row[0] for row in rows.all()}


def _node(department: Department) -> dict:
    return {
        "id": department.id,
        "name": department.name,
        "code": department.code,
        "parent_id": department.parent_id,
        "description": department.description,
        "created_at": department.created_at,
        "children": [],
    }


async def _load_tree(db: AsyncSession) -> list[dict]:
    """Load the whole tree in one query, then assemble it in memory."""
    base = (
        select(Department.id, Department.parent_id)
        .where(Department.parent_id.is_(None))
        .cte(name="department_tree", recursive=True)
    )
    tree = base.union(
        select(Department.id, Department.parent_id).join(base, Department.parent_id == base.c.id)
    )
    rows = (
        await db.execute(
            select(Department)
            .join(tree, Department.id == tree.c.id)
            .order_by(Department.parent_id.nullsfirst(), Department.id)
        )
    ).scalars().all()

    nodes = {department.id: _node(department) for department in rows}
    roots: list[dict] = []
    for department in rows:
        node = nodes[department.id]
        parent = nodes.get(department.parent_id) if department.parent_id is not None else None
        if parent is None or parent is node:
            roots.append(node)
        else:
            parent["children"].append(node)
    return roots


async def _count_references(db: AsyncSession, department_id: int) -> dict[str, int]:
    """Everything that still points at the row and would be orphaned by a delete."""
    assets_result = await db.execute(
        select(func.count(Asset.id)).where(Asset.department_id == department_id),
        execution_options={"include_deleted": True},
    )
    return {
        "assets": int(assets_result.scalar_one() or 0),
        "users": int(
            await db.scalar(
                select(func.count(User.id)).where(User.department_id == department_id)
            )
            or 0
        ),
        "transfers": int(
            await db.scalar(
                select(func.count(AssetTransferLog.id)).where(
                    or_(
                        AssetTransferLog.from_department_id == department_id,
                        AssetTransferLog.to_department_id == department_id,
                    )
                )
            )
            or 0
        ),
        # user_roles.scope_id is ON DELETE CASCADE: deleting the department would
        # silently widen the role scope, so an assignment blocks the delete.
        "role_scopes": int(
            await db.scalar(select(func.count(UserRole.id)).where(UserRole.scope_id == department_id))
            or 0
        ),
    }


# --------------------------------------------------------------------------- #
# Endpoints
# --------------------------------------------------------------------------- #
@router.get("")
async def list_departments(
    keyword: str | None = Query(None, description="搜索关键词"),
    parent_id: int | None = Query(None, description="父部门ID"),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    conditions = []
    if keyword:
        conditions.append(Department.name.ilike(f"%{keyword}%"))
    if parent_id is not None:
        conditions.append(Department.parent_id == parent_id)

    total = int(await db.scalar(select(func.count(Department.id)).where(*conditions)) or 0)
    result = await db.execute(
        select(Department)
        .where(*conditions)
        .order_by(Department.id)
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    return {"total": total, "items": result.scalars().all()}


@router.get("/tree")
async def get_department_tree(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """获取部门树形结构"""
    return await _load_tree(db)


# IMPORTANT: /export, /template and /import must stay above /{department_id},
# otherwise FastAPI matches them as {department_id}.
@router.get("/export")
async def export_departments(
    fields: str | None = Query(None, description="导出字段，逗号分隔，如'name,code,description'"),
    current_user: User = Depends(get_current_active_user),
):
    """导出部门为CSV（支持按字段导出，分批流式输出）"""
    selected = [f.strip() for f in (fields or "").split(",") if f.strip() in _FIELD_CONFIG]
    if not selected:
        selected = list(_ALL_FIELDS)

    filename = f"departments_{datetime.now().strftime('%Y%m%d_%H%M%S')}.csv"
    return StreamingResponse(
        _stream_departments_csv(selected),
        media_type="text/csv; charset=utf-8-sig",
        headers={"Content-Disposition": f"attachment; filename={filename}"},
    )


async def _stream_departments_csv(selected: list[str]) -> AsyncIterator[str]:
    # The request-scoped session is closed before a streaming body is sent.
    async with AsyncSessionLocal() as session:
        buffer = io.StringIO()
        buffer.write("\ufeff")
        writer = csv.writer(buffer)
        writer.writerow([_FIELD_CONFIG[f][0] for f in selected])
        yield buffer.getvalue()

        last_id = 0
        while True:
            batch = (
                await session.execute(
                    select(Department)
                    .where(Department.id > last_id)
                    .order_by(Department.id)
                    .limit(_EXPORT_BATCH_SIZE)
                )
            ).scalars().all()
            if not batch:
                break

            parent_ids = {dept.parent_id for dept in batch if dept.parent_id}
            parent_names: dict[int, str] = {}
            if parent_ids:
                parent_rows = await session.execute(
                    select(Department.id, Department.name).where(Department.id.in_(parent_ids))
                )
                parent_names = {row[0]: row[1] for row in parent_rows.all()}

            buffer.seek(0)
            buffer.truncate(0)
            for dept in batch:
                row = []
                for name in selected:
                    if name == "parent":
                        row.append(parent_names.get(dept.parent_id, "") if dept.parent_id else "")
                    else:
                        row.append(_FIELD_CONFIG[name][1](dept))
                writer.writerow(row)
            yield buffer.getvalue()
            last_id = batch[-1].id


@router.get("/template")
async def download_department_template(current_user: User = Depends(get_current_active_user)):
    """下载部门导入模板"""
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["部门名称", "编码", "上级部门名称", "描述"])
    writer.writerow(["示例部门", "DEPT01", "", "示例描述（上级部门名称留空表示顶级部门）"])
    return StreamingResponse(
        iter(["\ufeff" + output.getvalue()]),
        media_type="text/csv; charset=utf-8-sig",
        headers={"Content-Disposition": "attachment; filename=department_template.csv"},
    )


@router.post("/import")
async def import_departments(
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """批量导入部门(CSV格式)"""
    if not file.filename or not file.filename.lower().endswith(".csv"):
        raise HTTPException(status_code=400, detail="仅支持CSV文件")

    content = await file.read()
    try:
        decoded_content = content.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise HTTPException(
            status_code=400, detail="文件编码错误，请使用 UTF-8 编码的 CSV"
        ) from exc

    existing = (await db.execute(select(Department.id, Department.name, Department.code))).all()
    name_to_id: dict[str, int] = {row.name: row.id for row in existing if row.name}
    known_codes: set[str] = {row.code for row in existing if row.code}

    imported = 0
    skipped = 0
    errors: list[str] = []

    # ---- pass 1: create every row (parent_id left empty) and flush per row ----
    pending: list[tuple[int, Department, str | None]] = []
    reader = csv.DictReader(io.StringIO(decoded_content))
    for row_num, row in enumerate(reader, start=2):
        name = (row.get("部门名称") or "").strip()
        if not name:
            errors.append(f"第{row_num}行: 缺少必填字段(部门名称)")
            skipped += 1
            continue

        code = (row.get("编码") or "").strip() or None
        if code and code in known_codes:
            errors.append(f"第{row_num}行: 编码 {code} 已存在，已跳过")
            skipped += 1
            continue

        department = Department(
            name=name,
            code=code,
            parent_id=None,
            description=(row.get("描述") or "").strip() or None,
        )
        try:
            async with db.begin_nested():  # savepoint: a bad row cannot poison the batch
                db.add(department)
                await db.flush()  # assigns department.id
        except IntegrityError:
            errors.append(f"第{row_num}行: 编码 {code} 与现有数据冲突，已跳过")
            skipped += 1
            continue

        if code:
            known_codes.add(code)
        name_to_id[name] = department.id
        pending.append((row_num, department, (row.get("上级部门名称") or "").strip() or None))
        imported += 1

    # ---- pass 2: resolve parent names now that every row has an id ----
    entries: list[dict] = []
    for row_num, department, parent_name in pending:
        entry = {
            "row_num": row_num,
            "department": department,
            "parent_id": None,
            "error": None,
        }
        if parent_name:
            parent_id = name_to_id.get(parent_name)
            if parent_id is None:
                entry["error"] = f"第{row_num}行: 未找到上级部门'{parent_name}'，已跳过"
            elif parent_id == department.id:
                entry["error"] = f"第{row_num}行: 上级部门不能是自身，已跳过"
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
            if entry["department"].id not in rejected
            and (
                entry["error"] is not None
                or (entry["parent_id"] is not None and entry["parent_id"] in rejected)
            )
        ]
        if not newly:
            break
        for entry in newly:
            rejected.add(entry["department"].id)
            if entry["error"] is None:
                entry["error"] = f"第{entry['row_num']}行: 上级部门未能导入，已跳过"

    for entry in entries:
        department = entry["department"]
        if department.id in rejected:
            errors.append(entry["error"])
            skipped += 1
            imported -= 1
            await db.delete(department)  # still has parent_id=None, so no FK is violated
        elif entry["parent_id"] is not None:
            department.parent_id = entry["parent_id"]

    await log_action(
        db,
        biz_type=_BIZ_TYPE,
        biz_id=None,
        action="IMPORT",
        actor=current_user,
        before=None,
        after={"imported": imported, "skipped": skipped},
        summary=f"CSV 导入部门：成功 {imported} 条，跳过 {skipped} 条",
    )
    await db.commit()

    return {
        "message": "导入完成",
        "imported": imported,
        "skipped": skipped,
        "errors": errors[:_IMPORT_MAX_ERRORS],
    }


@router.get("/{department_id}")
async def get_department(
    department_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    return await _get_department(db, department_id)


@router.post("")
async def create_department(
    department_in: DepartmentCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    if department_in.parent_id is not None:
        await _ensure_parent_exists(db, department_in.parent_id)

    if department_in.code:
        conflict = await db.scalar(
            select(Department.id).where(Department.code == department_in.code)
        )
        if conflict is not None:
            raise HTTPException(status_code=400, detail="部门代码已存在")

    department = Department(**department_in.model_dump())
    db.add(department)
    await db.flush()
    await log_action(
        db,
        biz_type=_BIZ_TYPE,
        biz_id=department.id,
        action="CREATE",
        actor=current_user,
        before=None,
        after=snapshot(department, _SNAPSHOT_FIELDS),
        summary=f"新增部门：{department.name}",
    )
    await db.commit()
    await db.refresh(department)
    return department


@router.put("/{department_id}")
async def update_department(
    department_id: int,
    department_in: DepartmentUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    department = await _get_department(db, department_id)
    data = department_in.model_dump(exclude_unset=True)

    new_code = data.get("code")
    if new_code:
        conflict = await db.scalar(
            select(Department.id).where(
                Department.code == new_code, Department.id != department_id
            )
        )
        if conflict is not None:
            raise HTTPException(status_code=400, detail="部门代码已存在")

    new_parent_id = data.get("parent_id")
    if new_parent_id is not None:
        await _ensure_parent_exists(db, new_parent_id)
        if new_parent_id == department_id:
            raise HTTPException(status_code=400, detail="上级部门不能是自身")
        if new_parent_id in await _descendant_ids(db, department_id):
            raise HTTPException(status_code=400, detail="上级部门不能是该部门的下级部门")

    before = snapshot(department, _SNAPSHOT_FIELDS)
    for key, value in data.items():
        setattr(department, key, value)
    await db.flush()

    await log_action(
        db,
        biz_type=_BIZ_TYPE,
        biz_id=department.id,
        action="UPDATE",
        actor=current_user,
        before=before,
        after=snapshot(department, _SNAPSHOT_FIELDS),
        summary=f"修改部门：{department.name}",
    )
    await db.commit()
    await db.refresh(department)
    return department


@router.delete("/{department_id}")
async def delete_department(
    department_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    department = await _get_department(db, department_id)

    child_count = int(
        await db.scalar(
            select(func.count(Department.id)).where(Department.parent_id == department_id)
        )
        or 0
    )
    if child_count:
        raise HTTPException(
            status_code=409, detail=f"该部门下仍有 {child_count} 个子部门，无法删除"
        )

    refs = await _count_references(db, department_id)
    labels = {
        "assets": "个资产",
        "users": "个用户",
        "transfers": "条资产转移记录",
        "role_scopes": "个角色数据范围",
    }
    blockers = [
        f"{refs[key]} {suffix}" for key, suffix in labels.items() if refs.get(key)
    ]
    if blockers:
        raise HTTPException(
            status_code=409,
            detail=f"该部门仍被 {'、'.join(blockers)} 引用，无法删除",
        )

    before = snapshot(department, _SNAPSHOT_FIELDS)
    await db.delete(department)
    await log_action(
        db,
        biz_type=_BIZ_TYPE,
        biz_id=department_id,
        action="DELETE",
        actor=current_user,
        before=before,
        after=None,
        summary=f"删除部门：{department.name}",
    )
    await db.commit()
    return {"message": "删除成功"}
