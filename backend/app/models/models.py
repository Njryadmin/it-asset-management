from __future__ import annotations

import enum

from sqlalchemy import (
    Boolean,
    Column,
    Date,
    DateTime,
    Enum,
    ForeignKey,
    Integer,
    Numeric,
    String,
    Text,
)
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func, text

from app.core.database import Base


class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    username = Column(String(50), unique=True, index=True, nullable=False)
    email = Column(String(100), unique=True, index=True, nullable=False)
    hashed_password = Column(String(255), nullable=False)
    full_name = Column(String(100))
    is_active = Column(Boolean, default=True, nullable=False, server_default=text("true"))
    is_superuser = Column(Boolean, default=False, nullable=False, server_default=text("false"))
    password_change_required = Column(Boolean, default=True, nullable=False, server_default=text("true"))

    # --- session / credential security ---
    token_version = Column(Integer, nullable=False, default=0, server_default=text("0"))  # bump invalidates live tokens
    last_login_at = Column(DateTime(timezone=True), nullable=True)
    failed_login_attempts = Column(Integer, nullable=False, default=0, server_default=text("0"))
    locked_until = Column(DateTime(timezone=True), nullable=True)
    deleted_at = Column(DateTime(timezone=True), nullable=True, index=True)  # soft delete

    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), onupdate=func.now())
    department_id = Column(Integer, ForeignKey("departments.id"), nullable=True, index=True)

    assets = relationship("Asset", back_populates="assigned_to_user")
    purchase_requests = relationship("PurchaseRequest", back_populates="requester")
    department = relationship("Department", back_populates="users")
    role_assignments = relationship(
        "UserRole", back_populates="user", cascade="all, delete-orphan", lazy="selectin"
    )


class Category(Base):
    __tablename__ = "categories"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(100), nullable=False)
    code = Column(String(50), unique=True, index=True)
    parent_id = Column(Integer, ForeignKey("categories.id"), nullable=True, index=True)
    description = Column(Text)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), onupdate=func.now())

    parent = relationship("Category", remote_side=[id], backref="children")
    assets = relationship("Asset", back_populates="category")


class Supplier(Base):
    __tablename__ = "suppliers"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(200), nullable=False)
    code = Column(String(50), unique=True, index=True)
    contact_person = Column(String(100))
    phone = Column(String(50))
    email = Column(String(100))
    address = Column(Text)
    description = Column(Text)
    is_active = Column(Boolean, default=True, nullable=False, server_default=text("true"))
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), onupdate=func.now())

    assets = relationship("Asset", back_populates="supplier")
    purchase_requests = relationship("PurchaseRequest", back_populates="supplier")


class Department(Base):
    __tablename__ = "departments"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(100), nullable=False)
    code = Column(String(50), unique=True, index=True)
    parent_id = Column(Integer, ForeignKey("departments.id"), nullable=True, index=True)
    description = Column(Text)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), onupdate=func.now())

    parent = relationship("Department", remote_side=[id], backref="children")
    assets = relationship("Asset", back_populates="department")
    users = relationship("User", back_populates="department")


class AssetStatus(str, enum.Enum):
    IN_USE = "in_use"
    IDLE = "idle"
    MAINTENANCE = "maintenance"
    RETIRED = "retired"
    SCRAPPED = "scrapped"


class Asset(Base):
    __tablename__ = "assets"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(200), nullable=False)
    asset_code = Column(String(100), unique=True, index=True, nullable=False)
    serial_number = Column(String(100), unique=True, index=True)
    category_id = Column(Integer, ForeignKey("categories.id"), nullable=False, index=True)
    supplier_id = Column(Integer, ForeignKey("suppliers.id"), nullable=True, index=True)
    department_id = Column(Integer, ForeignKey("departments.id"), nullable=True, index=True)
    assigned_to = Column(Integer, ForeignKey("users.id"), nullable=True, index=True)
    # Traceability: which purchase request created this asset (v3.1)
    purchase_request_id = Column(
        Integer, ForeignKey("purchase_requests.id"), nullable=True, index=True
    )
    assigned_at = Column(DateTime(timezone=True), nullable=True)

    status = Column(Enum(AssetStatus), default=AssetStatus.IDLE, nullable=False, index=True)
    purchase_date = Column(Date, nullable=True)
    purchase_price = Column(Numeric(14, 2), nullable=True)
    warranty_expire_date = Column(Date, nullable=True, index=True)

    description = Column(Text)
    specs = Column(Text)  # JSON string for specifications
    region = Column(String(100), nullable=True, index=True)

    brand = Column(String(100), nullable=True)
    model = Column(String(100), nullable=True)
    location = Column(String(200), nullable=True)
    importance_level = Column(String(20), nullable=True, index=True)
    deleted_at = Column(DateTime(timezone=True), nullable=True, index=True)  # soft delete

    depreciation_years = Column(Integer, nullable=True)
    depreciation_method = Column(String(20), nullable=True)
    # percentage form: 5 means 5%
    salvage_rate = Column(Numeric(6, 2), nullable=True)
    scrapped_at = Column(DateTime(timezone=True), nullable=True)
    last_stocktake_at = Column(DateTime(timezone=True), nullable=True)

    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), onupdate=func.now())

    category = relationship("Category", back_populates="assets")
    supplier = relationship("Supplier", back_populates="assets")
    department = relationship("Department", back_populates="assets")
    assigned_to_user = relationship("User", back_populates="assets")
    purchase_request = relationship("PurchaseRequest")


class PurchaseRequestStatus(str, enum.Enum):
    DRAFT = "draft"
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    PURCHASED = "purchased"


class PurchaseRequest(Base):
    __tablename__ = "purchase_requests"

    id = Column(Integer, primary_key=True, index=True)
    title = Column(String(200), nullable=False)
    description = Column(Text)
    category_id = Column(Integer, ForeignKey("categories.id"), nullable=True, index=True)
    supplier_id = Column(Integer, ForeignKey("suppliers.id"), nullable=True, index=True)
    requester_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)

    quantity = Column(Integer, default=1, nullable=False, server_default=text("1"))
    estimated_price = Column(Numeric(14, 2), nullable=True)
    actual_price = Column(Numeric(14, 2), nullable=True)

    status = Column(
        Enum(PurchaseRequestStatus),
        default=PurchaseRequestStatus.DRAFT,
        nullable=False,
        index=True,
    )

    approver_comment = Column(Text)
    approved_at = Column(DateTime(timezone=True), nullable=True)
    purchased_at = Column(DateTime(timezone=True), nullable=True)

    region = Column(String(100), nullable=True)

    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), onupdate=func.now())

    category = relationship("Category")
    supplier = relationship("Supplier", back_populates="purchase_requests")
    requester = relationship("User", back_populates="purchase_requests")


class AssetTransferLog(Base):
    """资产转移记录"""

    __tablename__ = "asset_transfer_logs"

    id = Column(Integer, primary_key=True, index=True)
    asset_id = Column(Integer, ForeignKey("assets.id"), nullable=False, index=True)
    from_user_id = Column(Integer, ForeignKey("users.id"), nullable=True, index=True)
    to_user_id = Column(Integer, ForeignKey("users.id"), nullable=True, index=True)
    from_department_id = Column(Integer, ForeignKey("departments.id"), nullable=True)
    to_department_id = Column(Integer, ForeignKey("departments.id"), nullable=True)
    transfer_type = Column(String(50), nullable=False)  # assign/transfer/revoke
    reason = Column(Text, nullable=True)
    # 领用/归还：预计归还日与实际归还时间（v3.1）
    expected_return_date = Column(Date, nullable=True)
    returned_at = Column(DateTime(timezone=True), nullable=True)
    operator_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    asset = relationship("Asset")
    from_user = relationship("User", foreign_keys=[from_user_id])
    to_user = relationship("User", foreign_keys=[to_user_id])
    from_department = relationship("Department", foreign_keys=[from_department_id])
    to_department = relationship("Department", foreign_keys=[to_department_id])
    operator = relationship("User", foreign_keys=[operator_id])
