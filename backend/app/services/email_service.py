"""Outbound e-mail: templates, outbox enqueue and SMTP delivery.

Design notes
------------
* Templates are plain strings with ``{name}`` placeholders rendered by a tiny
  regex substitution, so no template engine is required and a value inserted
  from the context is never re-interpreted as a placeholder.
* ``enqueue`` never commits: the caller's transaction owns the commit (same rule
  as :mod:`app.services.audit_service`), which keeps "business change + e-mail
  queued" atomic.
* ``enqueue`` is idempotent through ``email_outbox.dedup_key``: the unique index
  is the last line of defence, a pre-check keeps the common repeated scan quiet.
* Delivery uses the standard library ``smtplib`` in a worker thread because it
  blocks; the SMTP password comes from the environment (``settings.SMTP_PASSWORD``)
  and is never stored in the database.
"""
from __future__ import annotations

import asyncio
import enum
import logging
import re
import smtplib
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from email.message import EmailMessage
from email.utils import formataddr
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models.notification import EmailOutbox, NotificationSetting

logger = logging.getLogger(__name__)

# Outbox statuses (see the model comment).
OUTBOX_STATUSES: tuple[str, ...] = ("queued", "sent", "failed", "skipped")

# Event keys, in the same order as init_db.DEFAULT_NOTIFICATION_EVENTS.
EVENT_TEMPLATE_KEYS: tuple[str, ...] = (
    "approval_pending",
    "approval_result",
    "warranty_expiring",
    "maintenance_due",
    "stocktake_diff",
    "disposal_pending",
    "daily_digest",
    "weekly_digest",
)

# Extra template that is not a user-toggleable event.
EXTRA_TEMPLATE_KEYS: tuple[str, ...] = ("test",)

TEMPLATE_KEYS: tuple[str, ...] = EVENT_TEMPLATE_KEYS + EXTRA_TEMPLATE_KEYS

# Human readable labels for the settings UI (the event code is a value, never a key).
EVENT_LABELS: dict[str, str] = {
    "approval_pending": "审批待处理",
    "approval_result": "审批结果通知",
    "warranty_expiring": "保修到期提醒",
    "maintenance_due": "维保到期提醒",
    "stocktake_diff": "盘点差异提醒",
    "disposal_pending": "报废待审批",
    "daily_digest": "每日摘要",
    "weekly_digest": "每周摘要",
}

# --------------------------------------------------------------------------- #
# Templates
# --------------------------------------------------------------------------- #
TEMPLATES: dict[str, dict[str, str]] = {
    "approval_pending": {
        "subject": "【待审批】{instanceNo} {bizTitle}",
        "body": (
            "您好：\n\n"
            "有一笔审批待您处理：\n"
            "- 审批单号：{instanceNo}\n"
            "- 事项：{bizTitle}\n"
            "- 申请人：{applicantName}\n"
            "- 当前进度：第 {currentStep} 步 / 共 {totalSteps} 步\n"
            "- 提交时间：{submittedAt}\n\n"
            "请登录 {systemName} 处理。\n"
        ),
    },
    "approval_result": {
        "subject": "【审批结果】{instanceNo} {result}",
        "body": (
            "您好：\n\n"
            "您提交的审批已有结果：\n"
            "- 审批单号：{instanceNo}\n"
            "- 事项：{bizTitle}\n"
            "- 结果：{result}\n"
            "- 审批人：{approverName}\n"
            "- 审批意见：{comment}\n"
            "- 处理时间：{decidedAt}\n\n"
            "请登录 {systemName} 查看详情。\n"
        ),
    },
    "warranty_expiring": {
        "subject": "【保修到期提醒】{assetName}（{assetCode}）剩余 {daysRemaining} 天",
        "body": (
            "您好：\n\n"
            "以下资产的保修即将到期：\n"
            "- 资产名称：{assetName}\n"
            "- 资产编码：{assetCode}\n"
            "- 保修到期日：{expireDate}\n"
            "- 剩余天数：{daysRemaining} 天\n"
            "- 责任人：{ownerName}\n"
            "- 所属部门：{departmentName}\n\n"
            "请及时安排延保或更换。本邮件由 {systemName} 自动发送。\n"
        ),
    },
    "maintenance_due": {
        "subject": "【维保到期提醒】{assetName}（{assetCode}）",
        "body": (
            "您好：\n\n"
            "以下资产即将到达维保日期：\n"
            "- 资产名称：{assetName}\n"
            "- 资产编码：{assetCode}\n"
            "- 维保类型：{maintenanceType}\n"
            "- 计划维保日期：{nextMaintenanceDate}\n"
            "- 剩余天数：{daysRemaining} 天\n"
            "- 上次维保服务商：{vendor}\n"
            "- 责任人：{ownerName}\n\n"
            "请提前安排维保。本邮件由 {systemName} 自动发送。\n"
        ),
    },
    "stocktake_diff": {
        "subject": "【盘点差异】{stocktakeName} 存在 {diffCount} 项差异",
        "body": (
            "您好：\n\n"
            "盘点任务出现差异：\n"
            "- 盘点单：{stocktakeCode} {stocktakeName}\n"
            "- 盘点资产总数：{totalCount}\n"
            "- 差异总数：{diffCount}（盘亏 {missingCount}，位置不符 {movedCount}）\n\n"
            "请登录 {systemName} 核对盘点明细。\n"
        ),
    },
    "disposal_pending": {
        "subject": "【报废待审】{assetName}（{assetCode}）",
        "body": (
            "您好：\n\n"
            "有一笔资产报废申请待审批：\n"
            "- 资产名称：{assetName}\n"
            "- 资产编码：{assetCode}\n"
            "- 申请人：{applicantName}\n"
            "- 报废原因：{reason}\n"
            "- 申请时间：{requestedAt}\n\n"
            "请登录 {systemName} 审批。\n"
        ),
    },
    "daily_digest": {
        "subject": "【每日摘要】{date} 资产运营概况",
        "body": (
            "您好：\n\n"
            "{date} 资产运营概况如下：\n"
            "- 资产总数：{totalAssets}\n"
            "- 在用资产：{inUseAssets}\n"
            "- 闲置资产：{idleAssets}\n"
            "- 7 天内保修到期：{warrantyExpiring7}\n"
            "- 30 天内保修到期：{warrantyExpiring30}\n"
            "- 30 天内维保到期：{maintenanceDue30}\n"
            "- 待审批：{approvalsPending}\n"
            "- 报废待审：{disposalsPending}\n"
            "- 盘点差异：{stocktakeDiffs}\n"
            "- 逾期未归还：{overdueReturns}\n\n"
            "本邮件由 {systemName} 自动发送。\n"
        ),
    },
    "weekly_digest": {
        "subject": "【每周摘要】{startDate} ~ {endDate} 资产运营概况",
        "body": (
            "您好：\n\n"
            "{startDate} 至 {endDate}（{week}）资产运营周报：\n"
            "- 资产总数：{totalAssets}\n"
            "- 本周新增资产：{newAssets}\n"
            "- 30 天内保修到期：{warrantyExpiring30}\n"
            "- 30 天内维保到期：{maintenanceDue30}\n"
            "- 待审批：{approvalsPending}\n"
            "- 报废待审：{disposalsPending}\n"
            "- 盘点差异：{stocktakeDiffs}\n"
            "- 逾期未归还：{overdueReturns}\n\n"
            "本邮件由 {systemName} 自动发送。\n"
        ),
    },
    "test": {
        "subject": "【测试邮件】{systemName} 通知测试",
        "body": (
            "您好，{userName}：\n\n"
            "这是一封来自 {systemName} 的测试邮件，用于验证 SMTP 配置是否正确。\n"
            "- 发送时间：{sentAt}\n"
            "- 收件地址：{toAddr}\n\n"
            "如果收到本邮件，说明邮件通知已可用。\n"
        ),
    },
}

_PLACEHOLDER_RE = re.compile(r"\{([A-Za-z_][A-Za-z0-9_]*)\}")
_ADDRESS_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

_SMTP_TIMEOUT_SECONDS = 15
_MAX_ERROR_LENGTH = 500
_MAX_SUBJECT_LENGTH = 300


# --------------------------------------------------------------------------- #
# Template helpers
# --------------------------------------------------------------------------- #
def _stringify(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, enum.Enum):
        return str(value.value)
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    return str(value)


def template_variables(template_key: str) -> list[str]:
    """Placeholder names used by a template, in order of first appearance."""
    tpl = TEMPLATES.get(template_key)
    if tpl is None:
        raise ValueError(f"未知的邮件模板：{template_key}")
    names: list[str] = []
    for source in (tpl["subject"], tpl["body"]):
        for match in _PLACEHOLDER_RE.finditer(source):
            name = match.group(1)
            if name not in names:
                names.append(name)
    return names


def render(template_key: str, context: Mapping[str, Any] | None = None) -> tuple[str, str]:
    """Fill a template. Missing variables become empty strings, never an error."""
    tpl = TEMPLATES.get(template_key)
    if tpl is None:
        raise ValueError(f"未知的邮件模板：{template_key}")
    values = {key: _stringify(value) for key, value in (context or {}).items()}

    def _replace(match: re.Match[str]) -> str:
        return values.get(match.group(1), "")

    subject = _PLACEHOLDER_RE.sub(_replace, tpl["subject"]).strip()
    body = _PLACEHOLDER_RE.sub(_replace, tpl["body"])
    return subject[:_MAX_SUBJECT_LENGTH], body


def normalize_address(value: str | None) -> str | None:
    """Return a trimmed address when it looks like one, otherwise None."""
    if not value:
        return None
    addr = value.strip()
    if not addr or len(addr) > 200 or not _ADDRESS_RE.match(addr):
        return None
    return addr


# --------------------------------------------------------------------------- #
# Settings helpers
# --------------------------------------------------------------------------- #
async def get_notification_setting(db: AsyncSession) -> NotificationSetting | None:
    """Load the singleton settings row (id = 1); None when it is not seeded."""
    return await db.get(NotificationSetting, 1)


def evaluate_event(setting: NotificationSetting | None, template_key: str) -> bool:
    """Whether an event is switched on.

    * ``test`` is an explicit admin action and is never gated.
    * A key that is absent from ``events`` defaults to enabled, so a partially
      written JSONB blob cannot silently mute notifications.
    """
    if template_key == "test":
        return True
    events = (setting.events if setting is not None else None) or {}
    if template_key in events:
        return bool(events[template_key])
    return True


def smtp_configured(setting: NotificationSetting | None) -> bool:
    """True only when delivery is switched on and host/from are filled in."""
    if setting is None or not setting.enabled:
        return False
    return bool((setting.smtp_host or "").strip() and (setting.smtp_from or "").strip())


# --------------------------------------------------------------------------- #
# Enqueue
# --------------------------------------------------------------------------- #
async def enqueue(
    db: AsyncSession,
    *,
    template_key: str,
    to_addr: str,
    context: Mapping[str, Any] | None = None,
    biz_type: str | None = None,
    biz_id: int | None = None,
    dedup_key: str | None = None,
    scheduled_at: datetime | None = None,
    force: bool = False,
) -> EmailOutbox | None:
    """Render a template and append a queued outbox row. **Does not commit.**

    Returns the new row, or None when the message is suppressed: an unknown
    event that is switched off, an unusable address, or a ``dedup_key`` that was
    already queued. ``force=True`` bypasses the event switch (manual send).
    """
    if template_key not in TEMPLATES:
        raise ValueError(f"未知的邮件模板：{template_key}")

    addr = normalize_address(to_addr)
    if addr is None:
        logger.debug("跳过邮件入队：收件地址无效 %r", to_addr)
        return None

    if not force:
        setting = await get_notification_setting(db)
        if not evaluate_event(setting, template_key):
            return None

    subject, body = render(template_key, context)

    if dedup_key:
        existing = await db.scalar(
            select(EmailOutbox.id).where(EmailOutbox.dedup_key == dedup_key)
        )
        if existing is not None:
            return None

    row = EmailOutbox(
        template_key=template_key,
        to_addr=addr,
        subject=subject[:_MAX_SUBJECT_LENGTH],
        body_text=body,
        body_html=None,
        biz_type=biz_type,
        biz_id=biz_id,
        dedup_key=dedup_key,
        status="queued",
        attempts=0,
    )
    if scheduled_at is not None:
        row.scheduled_at = scheduled_at

    if dedup_key:
        # A savepoint keeps the caller's transaction usable when two workers
        # race on the same dedup_key: only the insert is undone.
        try:
            async with db.begin_nested():
                db.add(row)
                await db.flush()
        except IntegrityError:
            logger.info("邮件去重冲突，跳过入队 dedup_key=%s", dedup_key)
            return None
    else:
        db.add(row)
        await db.flush()
    return row


# --------------------------------------------------------------------------- #
# Delivery
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class SmtpConfig:
    """Plain snapshot so the worker thread never touches an ORM instance."""

    host: str
    port: int
    user: str | None
    password: str
    from_addr: str
    from_name: str | None
    use_tls: bool


def smtp_config(setting: NotificationSetting | None) -> SmtpConfig | None:
    if not smtp_configured(setting):
        return None
    return SmtpConfig(
        host=(setting.smtp_host or "").strip(),
        port=int(setting.smtp_port or 587),
        user=(setting.smtp_user or "").strip() or None,
        password=settings.SMTP_PASSWORD,
        from_addr=(setting.smtp_from or "").strip(),
        from_name=(setting.smtp_from_name or "").strip() or None,
        use_tls=bool(setting.use_tls),
    )


def _smtp_send(cfg: SmtpConfig, to_addr: str, subject: str, body_text: str) -> None:
    """Blocking SMTP delivery (called through :func:`asyncio.to_thread`)."""
    message = EmailMessage()
    message["Subject"] = subject
    message["From"] = (
        formataddr((cfg.from_name, cfg.from_addr)) if cfg.from_name else cfg.from_addr
    )
    message["To"] = to_addr
    message.set_content(body_text)

    if cfg.port == 465:
        with smtplib.SMTP_SSL(cfg.host, cfg.port, timeout=_SMTP_TIMEOUT_SECONDS) as server:
            if cfg.user:
                server.login(cfg.user, cfg.password)
            server.send_message(message)
        return

    with smtplib.SMTP(cfg.host, cfg.port, timeout=_SMTP_TIMEOUT_SECONDS) as server:
        if cfg.use_tls:
            server.starttls()
        if cfg.user:
            server.login(cfg.user, cfg.password)
        server.send_message(message)


def retry_delay_seconds(attempts: int) -> int:
    """Exponential back-off: 60s, 120s, 240s ... capped at one hour."""
    return int(min(60 * (2 ** max(int(attempts) - 1, 0)), 3600))


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


async def deliver_one(
    db: AsyncSession,
    row: EmailOutbox,
    setting: NotificationSetting | None,
    *,
    now: datetime | None = None,
) -> str:
    """Attempt delivery of one outbox row and update it in place.

    Does not commit. Returns one of ``sent`` / ``failed`` / ``skipped`` /
    ``retried`` so callers can aggregate counts.
    """
    now = now or _utcnow()
    cfg = smtp_config(setting)
    if cfg is None:
        row.status = "skipped"
        row.last_error = "SMTP 未配置"
        return "skipped"

    try:
        await asyncio.to_thread(_smtp_send, cfg, row.to_addr, row.subject, row.body_text)
    except Exception as exc:  # network / auth / protocol errors
        row.attempts = int(row.attempts or 0) + 1
        row.last_error = f"{type(exc).__name__}: {exc}"[:_MAX_ERROR_LENGTH]
        if row.attempts >= int(settings.EMAIL_MAX_ATTEMPTS):
            row.status = "failed"
            logger.warning(
                "邮件发送失败（已放弃）id=%s to=%s attempts=%s：%s",
                row.id,
                row.to_addr,
                row.attempts,
                exc,
            )
            return "failed"
        row.status = "queued"
        row.scheduled_at = now + timedelta(seconds=retry_delay_seconds(row.attempts))
        logger.info(
            "邮件发送失败，稍后重试 id=%s to=%s attempts=%s：%s",
            row.id,
            row.to_addr,
            row.attempts,
            exc,
        )
        return "retried"

    row.status = "sent"
    row.sent_at = now
    row.last_error = None
    return "sent"


async def send_pending(db: AsyncSession, limit: int | None = None) -> dict[str, int]:
    """Deliver due queued rows (oldest first) and **commit** the batch.

    ``FOR UPDATE SKIP LOCKED`` lets several API workers run this loop at the
    same time without sending the same row twice.
    """
    batch = max(1, int(limit or settings.EMAIL_BATCH_SIZE))
    now = _utcnow()
    stmt = (
        select(EmailOutbox)
        .where(
            EmailOutbox.status == "queued",
            EmailOutbox.scheduled_at <= now,
        )
        .order_by(EmailOutbox.scheduled_at, EmailOutbox.id)
        .limit(batch)
        .with_for_update(skip_locked=True)
    )
    rows = list((await db.execute(stmt)).scalars().all())
    counts = {"sent": 0, "failed": 0, "skipped": 0, "retried": 0}
    if not rows:
        return counts

    setting = await get_notification_setting(db)
    for row in rows:
        outcome = await deliver_one(db, row, setting, now=now)
        counts[outcome] += 1
    await db.flush()
    await db.commit()
    return counts
