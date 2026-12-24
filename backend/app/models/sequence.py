from __future__ import annotations

from sqlalchemy import BigInteger, Column, String
from sqlalchemy.sql import text

from app.core.database import Base


class Sequence(Base):
    """Atomic counters for business numbering (asset codes, approval numbers)."""

    __tablename__ = "sequences"

    name = Column(String(100), primary_key=True)
    value = Column(BigInteger, nullable=False, default=0, server_default=text("0"))
