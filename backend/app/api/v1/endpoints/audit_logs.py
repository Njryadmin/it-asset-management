"""Audit log read endpoints.

Authorisation comes from the central route table (`audit:read`); the list is
ordered by `created_at DESC, id DESC` so paging never duplicates or skips rows,
and it filters only on columns the table actually indexes/stores.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import get_current_active_user
from app.core.database import get_db
from app.models import User
from app.models.audit_log import AuditLog

router = APIRouter(prefix="/audit-logs", tags=["审计日志"])


# ============ Schemas ============
class AuditLogResponse(BaseModel):
    id: int
    biz_type: str
    biz_id: Optional[int]
    action: str
    asset_code: Optional[str]
    actor_id: Optional[int]
    actor_name: Optional[str]
    actor_ip: Optional[str]
    before_state: Optional[dict]
    after_state: Optional[dict]
    change_summary: Optional[str]
    created_at: datetime

    class Config:
        from_attributes = True


class AuditLogListResponse(BaseModel):
    total: int
    items: List[AuditLogResponse]


def _as_utc(value: datetime) -> datetime:
    """`created_at` is timestamptz, so a naive bound must be pinned to UTC."""
    return value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)


# ============ Endpoints ============
@router.get("", response_model=AuditLogListResponse)
async def list_audit_logs(
    biz_type: Optional[str] = Query(None, description="业务类型"),
    biz_id: Optional[int] = Query(None, description="业务记录ID"),
    action: Optional[str] = Query(None, description="操作类型"),
    actor_id: Optional[int] = Query(None, description="操作人ID"),
    keyword: Optional[str] = Query(None, description="关键词搜索"),
    start_date: Optional[datetime] = Query(None, description="创建时间起"),
    end_date: Optional[datetime] = Query(None, description="创建时间止"),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """获取审计日志列表（分页、筛选）"""
    conditions = []
    if biz_type:
        conditions.append(AuditLog.biz_type == biz_type)
    if biz_id is not None:
        conditions.append(AuditLog.biz_id == biz_id)
    if action:
        conditions.append(AuditLog.action == action)
    if actor_id is not None:
        conditions.append(AuditLog.actor_id == actor_id)
    if keyword:
        pattern = f"%{keyword}%"
        conditions.append(
            or_(
                AuditLog.change_summary.ilike(pattern),
                AuditLog.actor_name.ilike(pattern),
                AuditLog.asset_code.ilike(pattern),
            )
        )
    if start_date is not None:
        conditions.append(AuditLog.created_at >= _as_utc(start_date))
    if end_date is not None:
        conditions.append(AuditLog.created_at <= _as_utc(end_date))

    total = int(await db.scalar(select(func.count(AuditLog.id)).where(*conditions)) or 0)

    result = await db.execute(
        select(AuditLog)
        .where(*conditions)
        .order_by(AuditLog.created_at.desc(), AuditLog.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    return {"total": total, "items": result.scalars().all()}


@router.get("/{audit_log_id}", response_model=AuditLogResponse)
async def get_audit_log(
    audit_log_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """获取审计日志详情"""
    audit_log = await db.scalar(select(AuditLog).where(AuditLog.id == audit_log_id))
    if audit_log is None:
        raise HTTPException(status_code=404, detail="审计日志不存在")
    return audit_log
