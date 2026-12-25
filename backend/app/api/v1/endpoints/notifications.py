"""E-mail notification endpoints: settings, test send, outbox log and digests.

The SMTP password never leaves the environment: reads only report
``passwordConfigured`` and writes never accept a password field.

Every response uses camelCase keys and keeps data identifiers in *values*
(``events`` is a list of ``{"key", "label", "enabled", "channels"}`` objects,
never an ``{event_key: bool}`` map) because the frontend response interceptor
rewrites snake_case dictionary keys to camelCase.
"""
from __future__ import annotations

import logging
from datetime import date, datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import get_current_active_user, get_permission_context
from app.core.config import settings
from app.core.database import get_db
from app.core.rbac import PermissionContext
from app.models.models import User
from app.models.notification import EmailOutbox, NotificationSetting
from app.schemas.notifications import (
    DigestRequest,
    NotificationSettingsUpdate,
    EmailTestRequest,
)
from app.services import background, email_service
from app.services.audit_service import log_action
from app.services.init_db import DEFAULT_NOTIFICATION_EVENTS

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/notifications", tags=["通知"])

_BIZ_TYPE = "notification_settings"
_SUPPORTED_CHANNELS = ["email"]
_DIGEST_TYPES = {"daily": "daily_digest", "weekly": "weekly_digest"}
# 可空的 SMTP 文本字段：显式传 null / 留空即清空
_CLEARABLE_FIELDS = frozenset({"smtp_host", "smtp_user", "smtp_from", "smtp_from_name"})


# --------------------------------------------------------------------------- #
# Payload builders
# --------------------------------------------------------------------------- #
def _event_items(setting: NotificationSetting | None) -> list[dict[str, Any]]:
    """Events as an array — the event code lives in the `key` value."""
    stored = (setting.events if setting is not None else None) or {}
    items: list[dict[str, Any]] = []
    for key in email_service.EVENT_TEMPLATE_KEYS:
        enabled = bool(stored.get(key, DEFAULT_NOTIFICATION_EVENTS.get(key, True)))
        items.append(
            {
                "key": key,
                "label": email_service.EVENT_LABELS.get(key, key),
                "enabled": enabled,
                "channels": list(_SUPPORTED_CHANNELS),
            }
        )
    return items


def _settings_payload(setting: NotificationSetting | None) -> dict[str, Any]:
    return {
        "enabled": bool(setting.enabled) if setting is not None else False,
        "smtpHost": setting.smtp_host if setting is not None else None,
        "smtpPort": int(setting.smtp_port or 587) if setting is not None else 587,
        "smtpUser": setting.smtp_user if setting is not None else None,
        "smtpFrom": setting.smtp_from if setting is not None else None,
        "smtpFromName": setting.smtp_from_name if setting is not None else None,
        "useTls": (
            bool(setting.use_tls)
            if setting is not None and setting.use_tls is not None
            else True
        ),
        "events": _event_items(setting),
        "passwordConfigured": bool(settings.SMTP_PASSWORD),
        "availableEvents": list(email_service.EVENT_TEMPLATE_KEYS),
        "templates": [
            {"key": key, "subject": email_service.TEMPLATES[key]["subject"]}
            for key in email_service.TEMPLATE_KEYS
        ],
    }


def _audit_snapshot(setting: NotificationSetting | None) -> dict[str, Any]:
    """Stored (non-secret) configuration for the audit before/after diff."""
    if setting is None:
        return {"exists": False}
    return {
        "exists": True,
        "enabled": bool(setting.enabled),
        "smtp_host": setting.smtp_host,
        "smtp_port": int(setting.smtp_port or 587),
        "smtp_user": setting.smtp_user,
        "smtp_from": setting.smtp_from,
        "smtp_from_name": setting.smtp_from_name,
        "use_tls": bool(setting.use_tls),
        # a list, not {event_key: bool}: audit payloads are returned as raw JSONB
        # and the frontend interceptor would rewrite snake_case dictionary keys.
        "events": [
            {"key": item["key"], "enabled": item["enabled"]}
            for item in _event_items(setting)
        ],
    }


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value is not None else None


def _outbox_item(row: EmailOutbox) -> dict[str, Any]:
    return {
        "id": row.id,
        "templateKey": row.template_key,
        "toAddr": row.to_addr,
        "subject": row.subject,
        "bizType": row.biz_type,
        "bizId": row.biz_id,
        "status": row.status,
        "attempts": int(row.attempts or 0),
        "lastError": row.last_error,
        "scheduledAt": _iso(row.scheduled_at),
        "sentAt": _iso(row.sent_at),
        "createdAt": _iso(row.created_at),
    }


# --------------------------------------------------------------------------- #
# Endpoints
# --------------------------------------------------------------------------- #
@router.get("/settings")
async def get_notification_settings(
    db: AsyncSession = Depends(get_db),
    ctx: PermissionContext = Depends(get_permission_context),
):
    """获取邮件通知配置（不含 SMTP 密码，仅返回 passwordConfigured）"""
    setting = await email_service.get_notification_setting(db)
    return _settings_payload(setting)


@router.put("/settings")
async def update_notification_settings(
    data: NotificationSettingsUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
    ctx: PermissionContext = Depends(get_permission_context),
):
    """更新邮件通知配置（不支持修改密码，密码只从环境变量读取）"""
    setting = await email_service.get_notification_setting(db)
    created = setting is None
    if setting is None:
        setting = NotificationSetting(id=1, events=dict(DEFAULT_NOTIFICATION_EVENTS))
        db.add(setting)
    before = None if created else _audit_snapshot(setting)

    payload = data.model_dump(exclude_unset=True)
    events = payload.pop("events", None)
    if events is not None:
        unknown = sorted(key for key in events if key not in DEFAULT_NOTIFICATION_EVENTS)
        if unknown:
            raise HTTPException(
                status_code=422, detail=f"未知的通知事件：{', '.join(unknown)}"
            )
        merged: dict[str, bool] = dict(DEFAULT_NOTIFICATION_EVENTS)
        for key, flag in (setting.events or {}).items():
            if key in DEFAULT_NOTIFICATION_EVENTS:
                merged[key] = bool(flag)
        for key, flag in events.items():
            merged[key] = bool(flag)
        setting.events = merged

    for field, value in payload.items():
        # 显式传 null（或留空）允许清空可空的 SMTP 文本字段；未传字段不在 payload 里，
        # 保持原值。enabled / use_tls / smtp_port 为非空列，忽略 null。
        if value is None and field not in _CLEARABLE_FIELDS:
            continue
        setattr(setting, field, value)

    await db.flush()
    await log_action(
        db,
        biz_type=_BIZ_TYPE,
        biz_id=1,
        action="CREATE" if created else "UPDATE",
        actor=current_user,
        before=before,
        after=_audit_snapshot(setting),
        summary="修改邮件通知配置",
    )
    await db.commit()
    return _settings_payload(setting)


@router.post("/test")
async def send_test_email(
    data: EmailTestRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
    ctx: PermissionContext = Depends(get_permission_context),
):
    """入队一封测试邮件并立即尝试发送"""
    context = {
        "userName": current_user.full_name or current_user.username,
        "sentAt": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC"),
        "toAddr": data.to,
        "systemName": settings.PROJECT_NAME,
    }
    row = await email_service.enqueue(
        db,
        template_key="test",
        to_addr=data.to,
        context=context,
        biz_type="notification_test",
        force=True,
    )
    if row is None:
        return {"queued": False, "sent": False, "error": "收件地址无效，邮件未入队"}

    setting = await email_service.get_notification_setting(db)
    outcome = await email_service.deliver_one(db, row, setting)
    await db.commit()

    result: dict[str, Any] = {"queued": True, "sent": outcome == "sent"}
    if outcome != "sent":
        result["error"] = row.last_error or "邮件发送失败"
    return result


@router.get("/outbox")
async def list_outbox(
    status_filter: str | None = Query(default=None, alias="status", max_length=20),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
    ctx: PermissionContext = Depends(get_permission_context),
):
    """分页查看邮件发送记录（可选按状态筛选）"""
    conditions = []
    if status_filter:
        if status_filter not in email_service.OUTBOX_STATUSES:
            raise HTTPException(
                status_code=422,
                detail="状态只能是 queued / sent / failed / skipped",
            )
        conditions.append(EmailOutbox.status == status_filter)

    total = int(
        await db.scalar(select(func.count(EmailOutbox.id)).where(*conditions)) or 0
    )
    rows = (
        await db.execute(
            select(EmailOutbox)
            .where(*conditions)
            .order_by(EmailOutbox.created_at.desc(), EmailOutbox.id.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    ).scalars().all()
    return {"total": total, "items": [_outbox_item(row) for row in rows]}


@router.post("/digest")
async def generate_digest(
    data: DigestRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
    ctx: PermissionContext = Depends(get_permission_context),
):
    """立即生成并入队一封摘要邮件（日报 / 周报，发给管理员）"""
    if data.type not in _DIGEST_TYPES:
        raise HTTPException(status_code=422, detail="摘要类型只能是 daily 或 weekly")

    today = date.today()
    if data.type == "daily":
        queued = await background.send_daily_digest(
            db, today, force=True, dedup=False
        )
    else:
        queued = await background.send_weekly_digest(
            db, today, force=True, dedup=False
        )
    await db.commit()
    return {"queued": queued}


@router.get("/templates")
async def list_templates(
    ctx: PermissionContext = Depends(get_permission_context),
):
    """列出全部邮件模板及其变量名"""
    return {
        "items": [
            {
                "key": key,
                "subject": email_service.TEMPLATES[key]["subject"],
                "variables": email_service.template_variables(key),
            }
            for key in email_service.TEMPLATE_KEYS
        ]
    }
