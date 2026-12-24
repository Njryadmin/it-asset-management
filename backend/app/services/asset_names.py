"""Resolve display names for asset rows.

`AssetResponse` only carries foreign-key ids, so list/detail responses would force
the UI to show raw numbers for the assignee, department, category and supplier.
This helper batch-loads the referenced names for one page of assets and writes them
onto the response objects, which keeps the number of queries constant (four at most)
no matter how many rows are returned.
"""
from __future__ import annotations

from typing import Iterable, Sequence

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.models import Asset, Category, Department, Supplier, User


class ReferenceNames:
    """Id → display name maps for one page of assets."""

    __slots__ = ("users", "departments", "categories", "suppliers")

    def __init__(
        self,
        users: dict[int, str],
        departments: dict[int, str],
        categories: dict[int, str],
        suppliers: dict[int, str],
    ) -> None:
        self.users = users
        self.departments = departments
        self.categories = categories
        self.suppliers = suppliers


async def _names_by_id(db: AsyncSession, model, ids: set[int], attr: str) -> dict[int, str]:
    if not ids:
        return {}
    column = getattr(model, attr)
    rows = (await db.execute(select(model.id, column).where(model.id.in_(ids)))).all()
    return {row[0]: row[1] for row in rows if row[1]}


async def load_reference_names(db: AsyncSession, assets: Iterable[Asset]) -> ReferenceNames:
    """Batch-load every name referenced by `assets` (soft-deleted rows simply stay absent)."""
    items: Sequence[Asset] = list(assets)
    user_ids = {a.assigned_to for a in items if a.assigned_to}
    department_ids = {a.department_id for a in items if a.department_id}
    category_ids = {a.category_id for a in items if a.category_id}
    supplier_ids = {a.supplier_id for a in items if a.supplier_id}

    users: dict[int, str] = {}
    if user_ids:
        # `full_name` is optional on users; fall back to the username so the UI
        # never receives an empty label for a real assignee.
        rows = (
            await db.execute(
                select(User.id, User.full_name, User.username).where(User.id.in_(user_ids))
            )
        ).all()
        users = {row[0]: (row[1] or row[2]) for row in rows}

    return ReferenceNames(
        users=users,
        departments=await _names_by_id(db, Department, department_ids, "name"),
        categories=await _names_by_id(db, Category, category_ids, "name"),
        suppliers=await _names_by_id(db, Supplier, supplier_ids, "name"),
    )


def apply_names(response, asset: Asset, names: ReferenceNames) -> None:
    """Write the resolved display names onto an `AssetResponse`-shaped object."""
    response.assigned_user_name = names.users.get(asset.assigned_to) if asset.assigned_to else None
    response.department_name = (
        names.departments.get(asset.department_id) if asset.department_id else None
    )
    response.category_name = names.categories.get(asset.category_id) if asset.category_id else None
    response.supplier_name = names.suppliers.get(asset.supplier_id) if asset.supplier_id else None
