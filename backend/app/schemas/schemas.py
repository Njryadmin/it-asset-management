"""Pydantic schemas.

Money fields are parsed as ``Decimal`` (so ``12.345`` cannot silently become
``12.34`` in a float) and serialised back as JSON numbers for the existing
frontend. Statuses are enums, so an invalid value is a 422 instead of a
database error at insert time.
"""
from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_serializer

from app.models.models import AssetStatus, PurchaseRequestStatus

Money = Decimal
ImportanceLevel = Literal["critical", "important", "normal", "low"]
DepreciationMethod = Literal["straight-line", "declining-balance"]
TransferType = Literal["assign", "transfer", "revoke"]


def _money_out(value: Decimal | None) -> float | None:
    return float(round(value, 2)) if value is not None else None


# ============ RBAC ============
class ScopeModel(BaseModel):
    scope_type: Literal["global", "department"] = "global"
    scope_id: int | None = None


class RoleAssignment(BaseModel):
    role_code: str
    scope_type: Literal["global", "department"] = "global"
    scope_id: int | None = None


class UserRolesUpdate(BaseModel):
    assignments: list[RoleAssignment] = Field(default_factory=list)


class RoleResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    code: str
    name: str
    description: str | None = None
    permissions: list[str] = Field(default_factory=list)
    is_builtin: bool = True


# ============ User ============
class UserBase(BaseModel):
    username: str = Field(..., min_length=3, max_length=50, pattern=r"^[A-Za-z0-9._-]+$")
    email: str = Field(..., max_length=100)
    full_name: str | None = Field(default=None, max_length=100)


class UserCreate(UserBase):
    password: str = Field(..., description="密码需满足强度策略")
    is_superuser: bool = False
    is_active: bool = True


class UserUpdate(BaseModel):
    email: str | None = Field(default=None, max_length=100)
    full_name: str | None = Field(default=None, max_length=100)
    password: str | None = None
    is_active: bool | None = None
    is_superuser: bool | None = None
    department_id: int | None = None


class UserResponse(UserBase):
    model_config = ConfigDict(from_attributes=True)

    id: int
    is_active: bool
    is_superuser: bool
    password_change_required: bool = False
    department_id: int | None = None
    last_login_at: datetime | None = None
    created_at: datetime
    roles: list[str] = Field(default_factory=list)
    permissions: list[str] = Field(default_factory=list)
    scopes: list[ScopeModel] = Field(default_factory=list)


class UserListResponse(BaseModel):
    total: int
    items: list[UserResponse]


class UserPermissionsResponse(BaseModel):
    roles: list[str] = Field(default_factory=list)
    permissions: list[str] = Field(default_factory=list)
    scopes: list[ScopeModel] = Field(default_factory=list)
    is_superuser: bool = False


class PasswordResetResponse(BaseModel):
    temporary_password: str
    message: str = "临时密码已生成，请通过安全渠道告知用户，首次登录必须修改"


# ============ Auth ============
class Token(BaseModel):
    access_token: str
    token_type: str = "bearer"
    password_change_required: bool = False


class TokenPayload(BaseModel):
    sub: int | None = None
    exp: datetime | None = None


class LoginRequest(BaseModel):
    username: str
    password: str


class PasswordChangeRequest(BaseModel):
    old_password: str | None = None
    new_password: str


class AdminPasswordChangeRequest(BaseModel):
    new_password: str


# ============ Category ============
class CategoryBase(BaseModel):
    name: str = Field(..., min_length=1, max_length=100)
    code: str | None = Field(default=None, max_length=50)
    parent_id: int | None = None
    description: str | None = None


class CategoryCreate(CategoryBase):
    pass


class CategoryUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    code: str | None = Field(default=None, max_length=50)
    parent_id: int | None = None
    description: str | None = None


class CategoryResponse(CategoryBase):
    model_config = ConfigDict(from_attributes=True)

    id: int
    created_at: datetime
    children: list["CategoryResponse"] = Field(default_factory=list)


# ============ Supplier ============
class SupplierBase(BaseModel):
    name: str = Field(..., min_length=1, max_length=200)
    code: str | None = Field(default=None, max_length=50)
    contact_person: str | None = Field(default=None, max_length=100)
    phone: str | None = Field(default=None, max_length=50)
    email: str | None = Field(default=None, max_length=100)
    address: str | None = None
    description: str | None = None


class SupplierCreate(SupplierBase):
    pass


class SupplierUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    code: str | None = Field(default=None, max_length=50)
    contact_person: str | None = Field(default=None, max_length=100)
    phone: str | None = Field(default=None, max_length=50)
    email: str | None = Field(default=None, max_length=100)
    address: str | None = None
    description: str | None = None
    is_active: bool | None = None


class SupplierResponse(SupplierBase):
    model_config = ConfigDict(from_attributes=True)

    id: int
    is_active: bool
    created_at: datetime


# ============ Department ============
class DepartmentBase(BaseModel):
    name: str = Field(..., min_length=1, max_length=100)
    code: str | None = Field(default=None, max_length=50)
    parent_id: int | None = None
    description: str | None = None


class DepartmentCreate(DepartmentBase):
    pass


class DepartmentUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    code: str | None = Field(default=None, max_length=50)
    parent_id: int | None = None
    description: str | None = None


class DepartmentResponse(DepartmentBase):
    model_config = ConfigDict(from_attributes=True)

    id: int
    created_at: datetime
    children: list["DepartmentResponse"] = Field(default_factory=list)


# ============ Asset ============
class AssetBase(BaseModel):
    name: str = Field(..., min_length=1, max_length=200)
    asset_code: str = Field(..., min_length=1, max_length=100)
    serial_number: str | None = Field(default=None, max_length=100)
    category_id: int
    supplier_id: int | None = None
    department_id: int | None = None
    assigned_to: int | None = None
    status: AssetStatus = AssetStatus.IDLE
    purchase_date: date | None = None
    purchase_price: Money | None = Field(default=None, ge=0, max_digits=14, decimal_places=2)
    warranty_expire_date: date | None = None
    description: str | None = None
    specs: str | None = None
    region: str | None = Field(default=None, max_length=100)
    brand: str | None = Field(default=None, max_length=100)
    model: str | None = Field(default=None, max_length=100)
    location: str | None = Field(default=None, max_length=200)
    importance_level: ImportanceLevel | None = None
    depreciation_years: int | None = Field(default=None, ge=1, le=50)
    depreciation_method: DepreciationMethod | None = None
    salvage_rate: Money | None = Field(default=None, ge=0, le=100, max_digits=6, decimal_places=2)


class AssetCreate(AssetBase):
    pass


class AssetUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    asset_code: str | None = Field(default=None, min_length=1, max_length=100)
    serial_number: str | None = Field(default=None, max_length=100)
    category_id: int | None = None
    supplier_id: int | None = None
    department_id: int | None = None
    assigned_to: int | None = None
    status: AssetStatus | None = None
    purchase_date: date | None = None
    purchase_price: Money | None = Field(default=None, ge=0, max_digits=14, decimal_places=2)
    warranty_expire_date: date | None = None
    description: str | None = None
    specs: str | None = None
    region: str | None = Field(default=None, max_length=100)
    brand: str | None = Field(default=None, max_length=100)
    model: str | None = Field(default=None, max_length=100)
    location: str | None = Field(default=None, max_length=200)
    importance_level: ImportanceLevel | None = None
    depreciation_years: int | None = Field(default=None, ge=1, le=50)
    depreciation_method: DepreciationMethod | None = None
    salvage_rate: Money | None = Field(default=None, ge=0, le=100, max_digits=6, decimal_places=2)


class AssetResponse(AssetBase):
    model_config = ConfigDict(from_attributes=True)

    id: int
    purchase_request_id: int | None = None
    assigned_at: datetime | None = None
    scrapped_at: datetime | None = None
    last_stocktake_at: datetime | None = None
    created_at: datetime
    updated_at: datetime | None = None
    deleted_at: datetime | None = None
    # Display names resolved by the endpoint (v3.1) so the UI never shows raw ids.
    assigned_user_name: str | None = None
    department_name: str | None = None
    category_name: str | None = None
    supplier_name: str | None = None

    @field_serializer("purchase_price", "salvage_rate")
    def _serialize_money(self, value: Decimal | None) -> float | None:
        return _money_out(value)


class AssetListResponse(BaseModel):
    total: int
    items: list[AssetResponse]


class AssetBatchRequest(BaseModel):
    asset_ids: list[int] = Field(..., min_length=1, max_length=500)


class AssetBatchTransferRequest(BaseModel):
    asset_ids: list[int] = Field(..., min_length=1, max_length=500)
    to_user_id: int | None = None
    to_department_id: int | None = None
    reason: str | None = Field(default=None, max_length=500)


# ============ Purchase request ============
class PurchaseRequestBase(BaseModel):
    title: str = Field(..., min_length=1, max_length=200)
    description: str | None = None
    category_id: int | None = None
    supplier_id: int | None = None
    quantity: int = Field(default=1, ge=1, le=100000)
    estimated_price: Money | None = Field(default=None, ge=0, max_digits=14, decimal_places=2)
    region: str | None = Field(default=None, max_length=100)


class PurchaseRequestCreate(PurchaseRequestBase):
    pass


class PurchaseRequestUpdate(BaseModel):
    """Status is deliberately absent: it only changes through the workflow."""

    title: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = None
    category_id: int | None = None
    supplier_id: int | None = None
    quantity: int | None = Field(default=None, ge=1, le=100000)
    estimated_price: Money | None = Field(default=None, ge=0, max_digits=14, decimal_places=2)
    region: str | None = Field(default=None, max_length=100)


class PurchaseRequestResponse(PurchaseRequestBase):
    model_config = ConfigDict(from_attributes=True)

    id: int
    requester_id: int
    status: PurchaseRequestStatus
    actual_price: Money | None = None
    approver_comment: str | None = None
    approved_at: datetime | None = None
    purchased_at: datetime | None = None
    created_at: datetime

    @field_serializer("estimated_price", "actual_price")
    def _serialize_money(self, value: Decimal | None) -> float | None:
        return _money_out(value)


class PurchaseRequestListResponse(BaseModel):
    total: int
    items: list[PurchaseRequestResponse]


class PurchaseActionRequest(BaseModel):
    comment: str | None = Field(default=None, max_length=1000)
    actual_price: Money | None = Field(default=None, ge=0, max_digits=14, decimal_places=2)


class PurchaseAssetSummary(BaseModel):
    """One asset created from a purchase request (入库后生成的资产摘要)."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    asset_code: str
    status: AssetStatus
    purchase_date: date | None = None
    purchase_price: Money | None = Field(default=None, max_digits=14, decimal_places=2)

    @field_serializer("purchase_price")
    def _serialize_money(self, value: Decimal | None) -> float | None:
        return _money_out(value)


# ============ Depreciation snapshots ============
class DepreciationSnapshotRequest(BaseModel):
    period: str = Field(
        ...,
        pattern=r"^\d{4}-(0[1-9]|1[0-2])$",
        description="快照期间 YYYY-MM",
    )


# ============ Dashboard ============
class DashboardStats(BaseModel):
    total_assets: int
    total_categories: int
    total_suppliers: int
    total_departments: int
    total_users: int
    total_purchase_requests: int

    assets_by_status: dict[str, Any]
    assets_by_category: dict[str, Any]
    recent_assets: list[AssetResponse]
    pending_purchase_requests: list[PurchaseRequestResponse]


# ============ Common ============
class PaginationParams(BaseModel):
    page: int = Field(default=1, ge=1)
    page_size: int = Field(default=20, ge=1, le=100)


class ListResponse(BaseModel):
    total: int
    items: list[Any]


CategoryResponse.model_rebuild()
DepartmentResponse.model_rebuild()


# ============ Asset transfer ============
class AssetTransferLogBase(BaseModel):
    asset_id: int
    from_user_id: int | None = None
    to_user_id: int | None = None
    from_department_id: int | None = None
    to_department_id: int | None = None
    transfer_type: TransferType
    reason: str | None = Field(default=None, max_length=500)
    expected_return_date: date | None = None
    returned_at: datetime | None = None


class AssetTransferLogCreate(AssetTransferLogBase):
    pass


class AssetTransferLogResponse(AssetTransferLogBase):
    model_config = ConfigDict(from_attributes=True)

    id: int
    operator_id: int
    created_at: datetime
    asset_name: str | None = None
    from_user_name: str | None = None
    to_user_name: str | None = None
    from_department_name: str | None = None
    to_department_name: str | None = None
    operator_name: str | None = None


class AssetTransferRequest(BaseModel):
    asset_id: int
    to_user_id: int | None = None
    to_department_id: int | None = None
    # When omitted the legacy meaning applies: a plain transfer (状态不变).
    transfer_type: TransferType | None = None
    expected_return_date: date | None = None
    reason: str | None = Field(default=None, max_length=500)
