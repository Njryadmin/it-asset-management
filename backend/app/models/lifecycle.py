"""Lifecycle tables added in v3.1.

Attachments (invoices, contracts, photos), asset disposals, stocktakes and
depreciation snapshots. Status columns are plain strings on purpose: the state
machines live in the service layer, and a CHECK constraint would have to be
re-created every time a new state is introduced.
"""
from __future__ import annotations

from sqlalchemy import (
    Column,
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func, text

from app.core.database import Base


class AssetAttachment(Base):
    """A file stored outside the public static directory, served only through
    an authenticated endpoint that re-checks the caller's data scope."""

    __tablename__ = "asset_attachments"

    id = Column(Integer, primary_key=True)
    asset_id = Column(
        Integer, ForeignKey("assets.id", ondelete="CASCADE"), nullable=False, index=True
    )
    kind = Column(
        String(30), nullable=False, default="other", server_default=text("'other'")
    )  # invoice | contract | warranty | photo | other
    original_name = Column(String(255), nullable=False)
    stored_name = Column(String(255), nullable=False, unique=True)
    content_type = Column(String(120), nullable=False)
    size_bytes = Column(Integer, nullable=False)
    sha256 = Column(String(64), nullable=False, index=True)
    uploaded_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())

    asset = relationship("Asset")
    uploader = relationship("User")


class AssetDisposal(Base):
    """Retirement request: pending -> approved | rejected -> completed.

    Only `complete` turns the asset into `scrapped`; a direct status edit is
    refused so that every scrapped asset has a reason, an approver and a
    disposal method behind it.
    """

    __tablename__ = "asset_disposals"

    id = Column(Integer, primary_key=True)
    asset_id = Column(Integer, ForeignKey("assets.id"), nullable=False, index=True)
    status = Column(
        String(20), nullable=False, default="pending", server_default=text("'pending'"), index=True
    )  # pending | approved | rejected | completed
    reason = Column(Text, nullable=False)
    method = Column(String(30), nullable=True)  # sale | donation | destruction | recycle | return_to_vendor
    residual_value = Column(Numeric(14, 2), nullable=True)
    requested_by = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    approved_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    approved_at = Column(DateTime(timezone=True), nullable=True)
    approver_comment = Column(Text, nullable=True)
    disposed_at = Column(DateTime(timezone=True), nullable=True)
    note = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at = Column(DateTime(timezone=True), nullable=True, onupdate=func.now())

    asset = relationship("Asset")
    requester = relationship("User", foreign_keys=[requested_by])
    approver = relationship("User", foreign_keys=[approved_by])


class Stocktake(Base):
    """Inventory count. Items are a snapshot of the assets in scope at creation."""

    __tablename__ = "stocktakes"

    id = Column(Integer, primary_key=True)
    code = Column(String(50), unique=True, nullable=False, index=True)
    name = Column(String(200), nullable=False)
    scope_type = Column(
        String(20), nullable=False, default="all", server_default=text("'all'")
    )  # all | department | category
    scope_id = Column(Integer, nullable=True, index=True)
    status = Column(
        String(20), nullable=False, default="draft", server_default=text("'draft'"), index=True
    )  # draft | in_progress | completed | cancelled
    note = Column(Text, nullable=True)
    created_by = Column(Integer, ForeignKey("users.id"), nullable=False)
    started_at = Column(DateTime(timezone=True), nullable=True)
    completed_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at = Column(DateTime(timezone=True), nullable=True, onupdate=func.now())

    items = relationship(
        "StocktakeItem", back_populates="stocktake", cascade="all, delete-orphan"
    )
    creator = relationship("User")


class StocktakeItem(Base):
    __tablename__ = "stocktake_items"
    __table_args__ = (UniqueConstraint("stocktake_id", "asset_id", name="uq_stocktake_asset"),)

    id = Column(Integer, primary_key=True)
    stocktake_id = Column(
        Integer, ForeignKey("stocktakes.id", ondelete="CASCADE"), nullable=False, index=True
    )
    asset_id = Column(Integer, ForeignKey("assets.id"), nullable=False, index=True)
    expected_status = Column(String(20), nullable=True)
    expected_department_id = Column(Integer, nullable=True)
    expected_user_id = Column(Integer, nullable=True)
    actual_status = Column(String(20), nullable=True)
    actual_department_id = Column(Integer, nullable=True)
    actual_user_id = Column(Integer, nullable=True)
    result = Column(
        String(20), nullable=False, default="pending", server_default=text("'pending'"), index=True
    )  # pending | match | missing | moved
    note = Column(Text, nullable=True)
    checked_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    checked_at = Column(DateTime(timezone=True), nullable=True)

    stocktake = relationship("Stocktake", back_populates="items")
    asset = relationship("Asset")
    checker = relationship("User")


class DepreciationSnapshot(Base):
    """Frozen book value for one month, so a report can be reproduced later."""

    __tablename__ = "depreciation_snapshots"
    __table_args__ = (UniqueConstraint("asset_id", "period", name="uq_depreciation_asset_period"),)

    id = Column(Integer, primary_key=True)
    asset_id = Column(Integer, ForeignKey("assets.id"), nullable=False, index=True)
    period = Column(String(7), nullable=False, index=True)  # YYYY-MM
    purchase_price = Column(Numeric(14, 2), nullable=True)
    accumulated = Column(Numeric(14, 2), nullable=False, default=0, server_default=text("0"))
    book_value = Column(Numeric(14, 2), nullable=False, default=0, server_default=text("0"))
    method = Column(String(20), nullable=True)
    years = Column(Integer, nullable=True)
    salvage_rate = Column(Numeric(6, 2), nullable=True)
    computed_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())

    asset = relationship("Asset")
