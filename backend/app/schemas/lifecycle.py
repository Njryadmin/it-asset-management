"""Schemas for the v3.1 lifecycle modules: attachments, disposals, stocktakes.

The wire format is camelCase while the Python attributes stay snake_case, so the
frontend can keep its existing naming. Requests accept either spelling
(``populate_by_name``); responses are serialised by alias, which is what FastAPI
does by default (``by_alias=True``).
"""
from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_serializer
from pydantic.alias_generators import to_camel

AttachmentKind = Literal["invoice", "contract", "warranty", "photo", "other"]
DisposalMethod = Literal["sale", "donation", "destruction", "recycle", "return_to_vendor"]
StocktakeScopeType = Literal["all", "department", "category"]
StocktakeItemResult = Literal["match", "missing", "moved"]


def _money_out(value: Decimal | None) -> float | None:
    return float(round(value, 2)) if value is not None else None


class LifecycleModel(BaseModel):
    """Base: camelCase aliases on the wire, snake_case in Python."""

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


# ============ Attachments ============
class AttachmentResponse(LifecycleModel):
    id: int
    asset_id: int
    kind: str
    original_name: str
    content_type: str
    size_bytes: int
    created_at: datetime | None = None
    uploaded_by: int | None = None


class AttachmentListResponse(LifecycleModel):
    total: int
    items: list[AttachmentResponse]


# ============ Disposals ============
class DisposalCreate(LifecycleModel):
    asset_id: int
    reason: str = Field(..., min_length=1, max_length=2000)
    method: DisposalMethod | None = None
    residual_value: Decimal | None = Field(
        default=None, ge=0, max_digits=14, decimal_places=2
    )
    note: str | None = Field(default=None, max_length=2000)


class DisposalApproveRequest(LifecycleModel):
    comment: str | None = Field(default=None, max_length=1000)


class DisposalRejectRequest(LifecycleModel):
    """A rejection must carry a reason."""

    comment: str = Field(..., min_length=1, max_length=1000)


class DisposalCompleteRequest(LifecycleModel):
    method: DisposalMethod
    residual_value: Decimal | None = Field(
        default=None, ge=0, max_digits=14, decimal_places=2
    )
    disposed_at: datetime | None = None
    note: str | None = Field(default=None, max_length=2000)


class DisposalResponse(LifecycleModel):
    id: int
    asset_id: int
    asset_name: str | None = None
    asset_code: str | None = None
    status: str
    reason: str
    method: str | None = None
    residual_value: Decimal | None = None
    requested_by: int
    requester_name: str | None = None
    approved_by: int | None = None
    approver_name: str | None = None
    approved_at: datetime | None = None
    approver_comment: str | None = None
    disposed_at: datetime | None = None
    note: str | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None

    @field_serializer("residual_value")
    def _serialize_money(self, value: Decimal | None) -> float | None:
        return _money_out(value)


class DisposalListResponse(LifecycleModel):
    total: int
    items: list[DisposalResponse]


# ============ Stocktakes ============
class StocktakeCreate(LifecycleModel):
    name: str = Field(..., min_length=1, max_length=200)
    scope_type: StocktakeScopeType = "all"
    scope_id: int | None = None
    note: str | None = Field(default=None, max_length=2000)


class StocktakeStats(LifecycleModel):
    total: int = 0
    pending: int = 0
    match: int = 0
    missing: int = 0
    moved: int = 0


class StocktakeResponse(LifecycleModel):
    id: int
    code: str
    name: str
    scope_type: str
    scope_id: int | None = None
    # 范围对象的显示名（部门名 / 分类名）；scope_type == "all" 时为 None。
    # 前端无需为显示名称再去申请 departments:read / categories:read 权限。
    scope_name: str | None = None
    status: str
    note: str | None = None
    item_count: int = 0
    created_by: int | None = None
    creator_name: str | None = None
    started_at: datetime | None = None
    completed_at: datetime | None = None
    created_at: datetime | None = None
    stats: StocktakeStats | None = None


class StocktakeListResponse(LifecycleModel):
    total: int
    items: list[StocktakeResponse]


class StocktakeItemUpdate(LifecycleModel):
    result: StocktakeItemResult
    actual_status: str | None = Field(default=None, max_length=20)
    actual_department_id: int | None = None
    actual_user_id: int | None = None
    note: str | None = Field(default=None, max_length=1000)


class StocktakeItemResponse(LifecycleModel):
    id: int
    stocktake_id: int
    asset_id: int
    asset_name: str | None = None
    asset_code: str | None = None
    expected_status: str | None = None
    expected_department_id: int | None = None
    expected_department_name: str | None = None
    expected_user_id: int | None = None
    expected_user_name: str | None = None
    actual_status: str | None = None
    actual_department_id: int | None = None
    actual_department_name: str | None = None
    actual_user_id: int | None = None
    actual_user_name: str | None = None
    result: str
    note: str | None = None
    checked_by: int | None = None
    checked_by_name: str | None = None
    checked_at: datetime | None = None


class StocktakeItemListResponse(LifecycleModel):
    total: int
    items: list[StocktakeItemResponse]
