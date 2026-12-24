"""Audit trail.

The writer never commits: the caller's transaction owns the commit, so an audit
entry cannot be persisted while the business change it describes is rolled back.
The actor IP is taken from the request context set by the middleware.

Every before/after payload goes through :func:`jsonable` before it reaches the
JSONB columns. Model attributes include ``Decimal`` money, dates and enums, which
the JSON encoder rejects; without this an audited write fails with a 500.
"""
from __future__ import annotations

import enum
import logging
from datetime import date, datetime, time
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging import client_ip_ctx
from app.models.audit_log import AuditLog

logger = logging.getLogger(__name__)


def jsonable(value: Any) -> Any:
    """Coerce model values into JSON-serialisable primitives."""
    if isinstance(value, enum.Enum):
        return jsonable(value.value)
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, (datetime, date, time)):
        return value.isoformat()
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, dict):
        return {str(key): jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set, frozenset)):
        return [jsonable(item) for item in value]
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    return str(value)


def _actor_fields(actor: Any) -> tuple[int | None, str | None]:
    if actor is None:
        return None, None
    if isinstance(actor, dict):
        return actor.get("id"), actor.get("full_name") or actor.get("username")
    return getattr(actor, "id", None), getattr(actor, "full_name", None) or getattr(
        actor, "username", None
    )


async def log_action(
    db: AsyncSession,
    *,
    biz_type: str,
    biz_id: int | None,
    action: str,
    actor: Any,
    before: dict[str, Any] | None = None,
    after: dict[str, Any] | None = None,
    asset_code: str | None = None,
    summary: str | None = None,
    actor_ip: str | None = None,
) -> AuditLog:
    """Append an audit entry to the current transaction (no commit)."""
    actor_id, actor_name = _actor_fields(actor)
    entry = AuditLog(
        biz_type=biz_type,
        biz_id=biz_id,
        action=action,
        asset_code=asset_code,
        actor_id=actor_id,
        actor_name=actor_name,
        actor_ip=actor_ip or client_ip_ctx.get(),
        before_state=jsonable(before) if before is not None else None,
        after_state=jsonable(after) if after is not None else None,
        change_summary=summary,
    )
    db.add(entry)
    await db.flush()
    return entry


def snapshot(obj: Any, fields: list[str]) -> dict[str, Any]:
    """Build a JSON-safe snapshot of a model instance for before/after diffs."""
    return {field: jsonable(getattr(obj, field, None)) for field in fields}
