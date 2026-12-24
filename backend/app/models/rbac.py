"""Role-based access control tables.

Design notes
------------
* A role owns a list of permission codes (``resource:action``). Keeping the list
  in JSONB avoids a second join table while staying queryable.
* ``UserRole`` carries the data scope: ``global`` sees everything, ``department``
  restricts asset visibility to one department and its descendants.
* ``users.is_superuser`` is kept for backward compatibility and is treated as
  "all permissions" by the permission resolver.
"""
from __future__ import annotations

from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func, text

from app.core.database import Base


class Role(Base):
    __tablename__ = "roles"

    id = Column(Integer, primary_key=True)
    code = Column(String(50), unique=True, nullable=False, index=True)
    name = Column(String(100), nullable=False)
    description = Column(Text, nullable=True)
    permissions = Column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    is_builtin = Column(Boolean, nullable=False, default=True, server_default=text("true"))
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at = Column(DateTime(timezone=True), nullable=True, onupdate=func.now())

    assignments = relationship("UserRole", back_populates="role", cascade="all, delete-orphan")


class UserRole(Base):
    __tablename__ = "user_roles"
    __table_args__ = (
        UniqueConstraint("user_id", "role_id", "scope_type", "scope_id", name="uq_user_role_scope"),
    )

    id = Column(Integer, primary_key=True)
    user_id = Column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    role_id = Column(
        Integer, ForeignKey("roles.id", ondelete="CASCADE"), nullable=False, index=True
    )
    scope_type = Column(
        String(20), nullable=False, default="global", server_default=text("'global'")
    )  # global | department
    scope_id = Column(
        Integer, ForeignKey("departments.id", ondelete="CASCADE"), nullable=True, index=True
    )
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())

    user = relationship("User", back_populates="role_assignments")
    role = relationship("Role", back_populates="assignments", lazy="selectin")
    scope_department = relationship("Department")
