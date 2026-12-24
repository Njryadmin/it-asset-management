"""Atomic, gap-free business numbering.

Counting rows (`count()+1`) or parsing the previous code (`max()+1`) both race
under concurrency and break once rows are deleted. A dedicated counter table is
updated with a single atomic statement instead.
"""
from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

_UPSERT = text(
    """
    INSERT INTO sequences (name, value) VALUES (:name, 1)
    ON CONFLICT (name) DO UPDATE SET value = sequences.value + 1
    RETURNING value
    """
)


async def next_value(db: AsyncSession, name: str) -> int:
    result = await db.execute(_UPSERT, {"name": name})
    return int(result.scalar_one())


async def next_asset_code(db: AsyncSession, prefix: str = "AST") -> str:
    """AST-202612-000123 — monotonic per month, never reused."""
    period = datetime.now(timezone.utc).strftime("%Y%m")
    seq = await next_value(db, f"asset:{period}")
    return f"{prefix}-{period}-{seq:06d}"


async def next_instance_no(db: AsyncSession, prefix: str = "APR") -> str:
    """APR-2026-00001 — monotonic per year."""
    period = datetime.now(timezone.utc).strftime("%Y")
    seq = await next_value(db, f"approval:{period}")
    return f"{prefix}-{period}-{seq:05d}"
