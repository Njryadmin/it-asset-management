"""Background tasks: outbox delivery loop and scheduled reminder scans/digests.

Wiring (owned by the application entry point, not by this module)::

    from app.services.background import start_background_tasks, stop_background_tasks
    # in the FastAPI lifespan: await start_background_tasks() before `yield`,
    # await stop_background_tasks() after it.

Two asyncio tasks are started:

* the e-mail worker calls :func:`email_service.send_pending` every
  ``EMAIL_WORKER_INTERVAL_SECONDS`` with a batch of ``EMAIL_BATCH_SIZE``;
* the scheduler ticks every ``SCHEDULER_INTERVAL_SECONDS``; at
  ``DAILY_DIGEST_HOUR`` it runs the reminder scans and the daily digest, and on
  ``WEEKLY_DIGEST_WEEKDAY`` it also sends the weekly digest.

Several API workers may run the same loop. Redis (``SET NX EX``) decides which
one executes a job and remembers that "today" / "this ISO week" already ran.
When Redis is unavailable the job still runs: every outbox insert carries a
``dedup_key``, so a second worker cannot queue the same e-mail twice.

Every job step uses its own session, so a failure in one step (for example a
table that a parallel module has not created yet) is logged and skipped without
losing the rows already queued by the previous steps.
"""
from __future__ import annotations

import asyncio
import hashlib
import logging
from collections.abc import Awaitable, Callable
from datetime import date, datetime, timedelta, timezone
from typing import Any

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import AsyncSessionLocal
from app.core.redis import get_redis, init_redis
from app.models.approval_flow import ApprovalFlow
from app.models.approval_instance import ApprovalInstance
from app.models.lifecycle import AssetDisposal, Stocktake, StocktakeItem
from app.models.maintenance_log import AssetMaintenanceLog
from app.models.models import (
    Asset,
    AssetStatus,
    AssetTransferLog,
    Department,
    PurchaseRequest,
    User,
)
from app.models.rbac import Role, UserRole
from app.services import email_service
from app.services.purchase_service import step_role

logger = logging.getLogger(__name__)

WARRANTY_WINDOW_DAYS = 30
MAINTENANCE_WINDOW_DAYS = 30
WEEKLY_WINDOW_DAYS = 7

_ACTIVE_STATUSES = (AssetStatus.IN_USE, AssetStatus.IDLE)

_TASKS: list[asyncio.Task] = []


# --------------------------------------------------------------------------- #
# Lifecycle
# --------------------------------------------------------------------------- #
async def start_background_tasks() -> None:
    """Start the worker + scheduler tasks (idempotent)."""
    if _TASKS:
        return
    if settings.EMAIL_WORKER_ENABLED:
        _TASKS.append(asyncio.create_task(email_worker_loop(), name="email-worker"))
    if settings.SCHEDULER_ENABLED:
        _TASKS.append(asyncio.create_task(scheduler_loop(), name="scheduler"))
    if _TASKS:
        logger.info("后台任务已启动：%s", ", ".join(task.get_name() for task in _TASKS))


async def stop_background_tasks() -> None:
    """Cancel the tasks and wait for them to unwind."""
    tasks = list(_TASKS)
    _TASKS.clear()
    if not tasks:
        return
    for task in tasks:
        task.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)
    logger.info("后台任务已停止")


async def email_worker_loop() -> None:
    interval = max(1, int(settings.EMAIL_WORKER_INTERVAL_SECONDS))
    while True:
        try:
            async with AsyncSessionLocal() as db:
                result = await email_service.send_pending(db, limit=settings.EMAIL_BATCH_SIZE)
            if any(result.values()):
                logger.info("邮件队列处理完成：%s", result)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("邮件发送循环异常，将在 %s 秒后重试", interval)
        await asyncio.sleep(interval)


async def scheduler_loop() -> None:
    interval = max(1, int(settings.SCHEDULER_INTERVAL_SECONDS))
    while True:
        try:
            await run_scheduled_jobs()
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("调度循环异常，将在 %s 秒后重试", interval)
        await asyncio.sleep(interval)


# --------------------------------------------------------------------------- #
# Schedule (Redis lock + "already ran" marker)
# --------------------------------------------------------------------------- #
def _local_now() -> datetime:
    """Local wall-clock time: DAILY_DIGEST_HOUR / WEEKLY_DIGEST_WEEKDAY are local."""
    return datetime.now().astimezone()


async def _redis_client():
    client = get_redis()
    if client is None:
        client = await init_redis()
    return client


async def _claim_once(
    client, *, done_key: str, lock_key: str, done_ttl: int, lock_ttl: int = 600
) -> bool:
    """True when this worker won the right to run the job.

    Redis unavailable -> fail open (run anyway); ``dedup_key`` keeps it idempotent.
    """
    if client is None:
        return True
    try:
        if await client.exists(done_key):
            return False
        return bool(await client.set(lock_key, "1", nx=True, ex=lock_ttl))
    except Exception as exc:
        logger.warning("读取调度标记失败，按未执行处理：%s", exc)
        return True


async def _mark_done(client, done_key: str, done_ttl: int) -> None:
    if client is None:
        return
    try:
        await client.set(done_key, "1", ex=done_ttl)
    except Exception as exc:
        logger.warning("写入调度标记失败：%s", exc)


async def _release(client, lock_key: str) -> None:
    if client is None:
        return
    try:
        await client.delete(lock_key)
    except Exception as exc:
        logger.warning("释放调度锁失败：%s", exc)


async def run_scheduled_jobs(now: datetime | None = None) -> dict[str, int]:
    """Run whatever is due at `now` (defaults to local wall-clock time)."""
    now = now or _local_now()
    client = await _redis_client()
    results: dict[str, int] = {}
    digest_hour = int(settings.DAILY_DIGEST_HOUR)

    if now.hour == digest_hour:
        day = now.date().isoformat()
        done_key = f"scheduler:daily:done:{day}"
        lock_key = f"scheduler:daily:lock:{day}"
        if await _claim_once(client, done_key=done_key, lock_key=lock_key, done_ttl=90_000):
            try:
                results.update(await run_daily_jobs(now))
                await _mark_done(client, done_key, 90_000)
            finally:
                await _release(client, lock_key)

    is_weekly_day = now.weekday() == int(settings.WEEKLY_DIGEST_WEEKDAY)
    if is_weekly_day and now.hour == digest_hour:
        iso = now.isocalendar()
        week = f"{iso[0]}-W{iso[1]:02d}"
        done_key = f"scheduler:weekly:done:{week}"
        lock_key = f"scheduler:weekly:lock:{week}"
        if await _claim_once(client, done_key=done_key, lock_key=lock_key, done_ttl=14 * 86400):
            try:
                results["weeklyDigest"] = await _run_step(
                    "weeklyDigest", send_weekly_digest, now.date()
                )
                await _mark_done(client, done_key, 14 * 86400)
            finally:
                await _release(client, lock_key)

    return results


async def run_daily_jobs(now: datetime | None = None) -> dict[str, int]:
    """Reminder scans + daily digest, each in its own session."""
    now = now or _local_now()
    today = now.date()
    steps: tuple[tuple[str, Callable[..., Awaitable[int]]], ...] = (
        ("warrantyExpiring", scan_warranty_expiring),
        ("maintenanceDue", scan_maintenance_due),
        ("approvalPending", scan_pending_approvals),
        ("disposalPending", scan_disposal_pending),
        ("stocktakeDiff", scan_stocktake_diff),
        ("dailyDigest", send_daily_digest),
    )
    results: dict[str, int] = {}
    for name, step in steps:
        results[name] = await _run_step(name, step, today)
    return results


async def _run_step(
    name: str, step: Callable[..., Awaitable[int]], today: date
) -> int:
    """Run one scan step; a failure is logged and never interrupts the loop."""
    try:
        async with AsyncSessionLocal() as db:
            try:
                count = int(await step(db, today) or 0)
                await db.commit()
                return count
            except Exception:
                await db.rollback()
                raise
    except Exception as exc:
        logger.warning("定时任务步骤 %s 失败（已跳过）：%s", name, exc)
        return 0


# --------------------------------------------------------------------------- #
# Shared helpers
# --------------------------------------------------------------------------- #
def _recipient_tag(to_addr: str) -> str:
    """Short, stable tag so one asset can mail several recipients per day.

    The outbox dedup_key is unique, so the recipient has to be part of it;
    hashing keeps the key inside its 200 character column.
    """
    return hashlib.sha1(to_addr.strip().lower().encode("utf-8")).hexdigest()[:10]


def _dedup_key(event: str, biz_id: int | None, to_addr: str, period: str) -> str:
    if biz_id is None:
        return f"{event}:{_recipient_tag(to_addr)}:{period}"
    return f"{event}:{biz_id}:{_recipient_tag(to_addr)}:{period}"


def _iso(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    return str(value)


def _person_name(full_name: str | None, username: str | None, fallback: str) -> str:
    return (full_name or "").strip() or (username or "").strip() or fallback


async def _table_exists(db: AsyncSession, table_name: str) -> bool:
    """Guard for tables owned by parallel modules (PostgreSQL ``to_regclass``)."""
    try:
        found = await db.scalar(
            text("SELECT to_regclass(:qualified)"), {"qualified": f"public.{table_name}"}
        )
    except Exception as exc:  # pragma: no cover - non-PostgreSQL / broken session
        logger.debug("检查表 %s 是否存在失败：%s", table_name, exc)
        return False
    return found is not None


async def _emails(db: AsyncSession, stmt) -> list[str]:
    rows = (await db.execute(stmt)).scalars().all()
    return sorted({addr for addr in (email_service.normalize_address(r) for r in rows) if addr})


async def admin_emails(db: AsyncSession) -> list[str]:
    """Active superusers with a usable e-mail address."""
    return await _emails(
        db,
        select(User.email).where(
            User.is_superuser.is_(True),
            User.is_active.is_(True),
            User.deleted_at.is_(None),
        ),
    )


async def _permission_emails(db: AsyncSession, permission: str) -> list[str]:
    """Users whose role carries `permission` (JSONB array containment)."""
    return await _emails(
        db,
        select(User.email)
        .join(UserRole, UserRole.user_id == User.id)
        .join(Role, Role.id == UserRole.role_id)
        .where(
            Role.permissions.contains([permission]),
            User.is_active.is_(True),
            User.deleted_at.is_(None),
        ),
    )


async def _role_emails(db: AsyncSession, role_code: str) -> list[str]:
    return await _emails(
        db,
        select(User.email)
        .join(UserRole, UserRole.user_id == User.id)
        .join(Role, Role.id == UserRole.role_id)
        .where(
            Role.code == role_code,
            User.is_active.is_(True),
            User.deleted_at.is_(None),
        ),
    )


def _recipients(*groups: list[str] | None, extra: str | None = None) -> list[str]:
    """Merge recipient lists, dropping gaps and duplicates while keeping order."""
    ordered: list[str] = []
    for group in groups:
        for addr in group or []:
            if addr and addr not in ordered:
                ordered.append(addr)
    if extra:
        normalized = email_service.normalize_address(extra)
        if normalized and normalized not in ordered:
            ordered.append(normalized)
    return ordered


# --------------------------------------------------------------------------- #
# Scans
# --------------------------------------------------------------------------- #
async def scan_warranty_expiring(db: AsyncSession, today: date | None = None) -> int:
    """Warranty expiring within 30 days -> owner + admins, one mail a day."""
    today = today or _local_now().date()
    threshold = today + timedelta(days=WARRANTY_WINDOW_DAYS)
    rows = (
        await db.execute(
            select(Asset, User.email, User.full_name, User.username, Department.name)
            .outerjoin(User, User.id == Asset.assigned_to)
            .outerjoin(Department, Department.id == Asset.department_id)
            .where(
                Asset.deleted_at.is_(None),
                Asset.warranty_expire_date.isnot(None),
                Asset.warranty_expire_date >= today,
                Asset.warranty_expire_date <= threshold,
                Asset.status.in_(_ACTIVE_STATUSES),
            )
            .order_by(Asset.warranty_expire_date, Asset.id)
        )
    ).all()
    if not rows:
        return 0

    admins = await admin_emails(db)
    period = today.isoformat()
    queued = 0
    for asset, owner_email, owner_name, owner_username, department_name in rows:
        expire = asset.warranty_expire_date
        context = {
            "assetName": asset.name,
            "assetCode": asset.asset_code,
            "expireDate": _iso(expire),
            "daysRemaining": (expire - today).days if expire else "",
            "ownerName": _person_name(owner_name, owner_username, "未指派"),
            "departmentName": department_name or "未分配",
            "systemName": settings.PROJECT_NAME,
        }
        for addr in _recipients(admins, extra=owner_email):
            row = await email_service.enqueue(
                db,
                template_key="warranty_expiring",
                to_addr=addr,
                context=context,
                biz_type="asset",
                biz_id=asset.id,
                dedup_key=_dedup_key("warranty_expiring", asset.id, addr, period),
            )
            queued += 1 if row is not None else 0
    return queued


async def scan_maintenance_due(db: AsyncSession, today: date | None = None) -> int:
    """Maintenance due within 30 days -> owner + admins."""
    today = today or _local_now().date()
    threshold = today + timedelta(days=MAINTENANCE_WINDOW_DAYS)
    rows = (
        await db.execute(
            select(
                AssetMaintenanceLog,
                Asset,
                User.email,
                User.full_name,
                User.username,
            )
            .join(Asset, Asset.id == AssetMaintenanceLog.asset_id)
            .outerjoin(User, User.id == Asset.assigned_to)
            .where(
                Asset.deleted_at.is_(None),
                AssetMaintenanceLog.next_maintenance_date.isnot(None),
                AssetMaintenanceLog.next_maintenance_date >= today,
                AssetMaintenanceLog.next_maintenance_date <= threshold,
                Asset.status.in_(_ACTIVE_STATUSES),
            )
            .order_by(AssetMaintenanceLog.next_maintenance_date, AssetMaintenanceLog.id)
        )
    ).all()
    if not rows:
        return 0

    admins = await admin_emails(db)
    period = today.isoformat()
    queued = 0
    for log, asset, owner_email, owner_name, owner_username in rows:
        next_date = log.next_maintenance_date
        context = {
            "assetName": asset.name,
            "assetCode": asset.asset_code,
            "maintenanceType": log.maintenance_type,
            "nextMaintenanceDate": _iso(next_date),
            "daysRemaining": (next_date - today).days if next_date else "",
            "vendor": log.vendor or "—",
            "ownerName": _person_name(owner_name, owner_username, "未指派"),
            "systemName": settings.PROJECT_NAME,
        }
        for addr in _recipients(admins, extra=owner_email):
            row = await email_service.enqueue(
                db,
                template_key="maintenance_due",
                to_addr=addr,
                context=context,
                biz_type="asset",
                biz_id=asset.id,
                dedup_key=_dedup_key("maintenance_due", asset.id, addr, period),
            )
            queued += 1 if row is not None else 0
    return queued


async def scan_pending_approvals(db: AsyncSession, today: date | None = None) -> int:
    """Pending approval instances -> admins + the role of the current step."""
    today = today or _local_now().date()
    period = today.isoformat()
    instances = list(
        (
            await db.execute(
                select(ApprovalInstance)
                .where(ApprovalInstance.status == "pending")
                .order_by(ApprovalInstance.created_at, ApprovalInstance.id)
            )
        )
        .scalars()
        .all()
    )
    if not instances:
        return 0

    admins = await admin_emails(db)
    flows = {
        flow.id: flow for flow in (await db.execute(select(ApprovalFlow))).scalars().all()
    }
    pr_ids = {
        int(item.biz_id)
        for item in instances
        if item.biz_type == "purchase_request" and item.biz_id
    }
    titles: dict[int, str] = {}
    if pr_ids:
        titles = {
            int(pid): title
            for pid, title in (
                await db.execute(
                    select(PurchaseRequest.id, PurchaseRequest.title).where(
                        PurchaseRequest.id.in_(pr_ids)
                    )
                )
            ).all()
        }

    role_cache: dict[str, list[str]] = {}
    queued = 0
    for instance in instances:
        role_code = step_role(flows.get(instance.flow_id), instance.current_step or 1)
        role_members: list[str] = []
        if role_code:
            if role_code not in role_cache:
                role_cache[role_code] = await _role_emails(db, role_code)
            role_members = role_cache[role_code]
        context = {
            "instanceNo": instance.instance_no,
            "bizTitle": titles.get(int(instance.biz_id)) or f"{instance.biz_type} #{instance.biz_id}",
            "applicantName": instance.applicant_name or "—",
            "currentStep": instance.current_step or 1,
            "totalSteps": instance.total_steps or 1,
            "submittedAt": _iso(instance.created_at) or "—",
            "systemName": settings.PROJECT_NAME,
        }
        for addr in _recipients(admins, role_members):
            row = await email_service.enqueue(
                db,
                template_key="approval_pending",
                to_addr=addr,
                context=context,
                biz_type="approval_instance",
                biz_id=int(instance.id),
                dedup_key=_dedup_key("approval_pending", int(instance.id), addr, period),
            )
            queued += 1 if row is not None else 0
    return queued


async def scan_disposal_pending(db: AsyncSession, today: date | None = None) -> int:
    """Pending asset disposals -> admins + holders of `disposals:approve`."""
    if not await _table_exists(db, "asset_disposals"):
        logger.info("asset_disposals 表尚不存在，跳过报废待审提醒")
        return 0
    today = today or _local_now().date()
    period = today.isoformat()
    rows = (
        await db.execute(
            select(AssetDisposal, Asset)
            .join(Asset, Asset.id == AssetDisposal.asset_id)
            .where(AssetDisposal.status == "pending")
            .order_by(AssetDisposal.created_at, AssetDisposal.id)
        )
    ).all()
    if not rows:
        return 0

    requesters = {
        int(disposal.requested_by)
        for disposal, _asset in rows
        if disposal.requested_by
    }
    names: dict[int, str] = {}
    if requesters:
        names = {
            int(uid): _person_name(full_name, username, f"用户 {uid}")
            for uid, full_name, username in (
                await db.execute(
                    select(User.id, User.full_name, User.username).where(
                        User.id.in_(requesters)
                    )
                )
            ).all()
        }

    recipients = _recipients(await admin_emails(db), await _permission_emails(db, "disposals:approve"))
    queued = 0
    for disposal, asset in rows:
        context = {
            "assetName": asset.name,
            "assetCode": asset.asset_code,
            "applicantName": names.get(int(disposal.requested_by), "—"),
            "reason": disposal.reason or "—",
            "requestedAt": _iso(disposal.created_at) or "—",
            "systemName": settings.PROJECT_NAME,
        }
        for addr in recipients:
            row = await email_service.enqueue(
                db,
                template_key="disposal_pending",
                to_addr=addr,
                context=context,
                biz_type="asset_disposal",
                biz_id=int(disposal.id),
                dedup_key=_dedup_key("disposal_pending", int(disposal.id), addr, period),
            )
            queued += 1 if row is not None else 0
    return queued


async def scan_stocktake_diff(db: AsyncSession, today: date | None = None) -> int:
    """Stocktakes with missing / moved items -> admins + the stocktake creator."""
    if not await _table_exists(db, "stocktakes"):
        logger.info("stocktakes 表尚不存在，跳过盘点差异提醒")
        return 0
    today = today or _local_now().date()
    period = today.isoformat()
    rows = (
        await db.execute(
            select(
                Stocktake,
                StocktakeItem.result,
                func.count(StocktakeItem.id),
            )
            .join(StocktakeItem, StocktakeItem.stocktake_id == Stocktake.id)
            .where(
                Stocktake.status != "cancelled",
                StocktakeItem.result.in_(("missing", "moved")),
            )
            .group_by(Stocktake.id, StocktakeItem.result)
        )
    ).all()
    if not rows:
        return 0

    grouped: dict[int, dict[str, Any]] = {}
    for stocktake, result, count in rows:
        entry = grouped.setdefault(
            int(stocktake.id),
            {"stocktake": stocktake, "missing": 0, "moved": 0},
        )
        entry[result] = int(count or 0)

    ids = list(grouped)
    totals = {
        int(sid): int(total)
        for sid, total in (
            await db.execute(
                select(StocktakeItem.stocktake_id, func.count(StocktakeItem.id))
                .where(StocktakeItem.stocktake_id.in_(ids))
                .group_by(StocktakeItem.stocktake_id)
            )
        ).all()
    }
    creator_ids = {
        int(entry["stocktake"].created_by)
        for entry in grouped.values()
        if entry["stocktake"].created_by
    }
    creator_emails: dict[int, str] = {}
    if creator_ids:
        creator_emails = {
            int(uid): addr
            for uid, addr in (
                await db.execute(
                    select(User.id, User.email).where(
                        User.id.in_(creator_ids),
                        User.is_active.is_(True),
                        User.deleted_at.is_(None),
                    )
                )
            ).all()
        }

    admins = await admin_emails(db)
    queued = 0
    for sid, entry in grouped.items():
        stocktake = entry["stocktake"]
        missing = int(entry["missing"])
        moved = int(entry["moved"])
        context = {
            "stocktakeName": stocktake.name,
            "stocktakeCode": stocktake.code,
            "totalCount": totals.get(sid, missing + moved),
            "diffCount": missing + moved,
            "missingCount": missing,
            "movedCount": moved,
            "systemName": settings.PROJECT_NAME,
        }
        recipients = _recipients(admins, extra=creator_emails.get(int(stocktake.created_by)))
        for addr in recipients:
            row = await email_service.enqueue(
                db,
                template_key="stocktake_diff",
                to_addr=addr,
                context=context,
                biz_type="stocktake",
                biz_id=sid,
                dedup_key=_dedup_key("stocktake_diff", sid, addr, period),
            )
            queued += 1 if row is not None else 0
    return queued


# --------------------------------------------------------------------------- #
# Digests
# --------------------------------------------------------------------------- #
async def collect_summary(db: AsyncSession, today: date | None = None) -> dict[str, int]:
    """Digest numbers. A table owned by a parallel module simply contributes 0."""
    today = today or _local_now().date()
    in_7 = today + timedelta(days=7)
    in_30 = today + timedelta(days=30)
    active = Asset.status.in_(_ACTIVE_STATUSES)

    async def _count(stmt) -> int:
        return int(await db.scalar(stmt) or 0)

    summary: dict[str, int] = {}
    summary["totalAssets"] = await _count(
        select(func.count(Asset.id)).where(Asset.deleted_at.is_(None))
    )
    summary["inUseAssets"] = await _count(
        select(func.count(Asset.id)).where(Asset.status == AssetStatus.IN_USE)
    )
    summary["idleAssets"] = await _count(
        select(func.count(Asset.id)).where(Asset.status == AssetStatus.IDLE)
    )
    summary["warrantyExpiring7"] = await _count(
        select(func.count(Asset.id)).where(
            Asset.warranty_expire_date.isnot(None),
            Asset.warranty_expire_date >= today,
            Asset.warranty_expire_date <= in_7,
            active,
        )
    )
    summary["warrantyExpiring30"] = await _count(
        select(func.count(Asset.id)).where(
            Asset.warranty_expire_date.isnot(None),
            Asset.warranty_expire_date >= today,
            Asset.warranty_expire_date <= in_30,
            active,
        )
    )
    summary["maintenanceDue30"] = await _count(
        select(func.count(AssetMaintenanceLog.id))
        .join(Asset, Asset.id == AssetMaintenanceLog.asset_id)
        .where(
            AssetMaintenanceLog.next_maintenance_date.isnot(None),
            AssetMaintenanceLog.next_maintenance_date >= today,
            AssetMaintenanceLog.next_maintenance_date <= in_30,
            active,
        )
    )
    summary["approvalsPending"] = await _count(
        select(func.count(ApprovalInstance.id)).where(ApprovalInstance.status == "pending")
    )

    summary["disposalsPending"] = 0
    if await _table_exists(db, "asset_disposals"):
        summary["disposalsPending"] = await _count(
            select(func.count(AssetDisposal.id)).where(AssetDisposal.status == "pending")
        )

    summary["stocktakeDiffs"] = 0
    if await _table_exists(db, "stocktakes"):
        summary["stocktakeDiffs"] = await _count(
            select(func.count(StocktakeItem.id))
            .join(Stocktake, Stocktake.id == StocktakeItem.stocktake_id)
            .where(
                Stocktake.status != "cancelled",
                StocktakeItem.result.in_(("missing", "moved")),
            )
        )

    summary["overdueReturns"] = await _count(
        select(func.count(AssetTransferLog.id)).where(
            AssetTransferLog.expected_return_date.isnot(None),
            AssetTransferLog.expected_return_date < today,
            AssetTransferLog.returned_at.is_(None),
        )
    )
    summary["newAssets7Days"] = await _count(
        select(func.count(Asset.id)).where(
            Asset.created_at >= datetime.now(timezone.utc) - timedelta(days=WEEKLY_WINDOW_DAYS)
        )
    )
    return summary


async def send_daily_digest(
    db: AsyncSession, today: date | None = None, *, force: bool = False, dedup: bool = True
) -> int:
    """Queue the daily digest for every administrator."""
    today = today or _local_now().date()
    recipients = await admin_emails(db)
    if not recipients:
        return 0
    summary = await collect_summary(db, today)
    context: dict[str, Any] = {
        "date": today.isoformat(),
        "totalAssets": summary["totalAssets"],
        "inUseAssets": summary["inUseAssets"],
        "idleAssets": summary["idleAssets"],
        "warrantyExpiring7": summary["warrantyExpiring7"],
        "warrantyExpiring30": summary["warrantyExpiring30"],
        "maintenanceDue30": summary["maintenanceDue30"],
        "approvalsPending": summary["approvalsPending"],
        "disposalsPending": summary["disposalsPending"],
        "stocktakeDiffs": summary["stocktakeDiffs"],
        "overdueReturns": summary["overdueReturns"],
        "systemName": settings.PROJECT_NAME,
    }
    queued = 0
    for addr in recipients:
        row = await email_service.enqueue(
            db,
            template_key="daily_digest",
            to_addr=addr,
            context=context,
            biz_type="digest",
            dedup_key=_dedup_key("daily_digest", None, addr, today.isoformat()) if dedup else None,
            force=force,
        )
        queued += 1 if row is not None else 0
    return queued


async def send_weekly_digest(
    db: AsyncSession, today: date | None = None, *, force: bool = False, dedup: bool = True
) -> int:
    """Queue the weekly digest (last 7 days) for every administrator."""
    today = today or _local_now().date()
    recipients = await admin_emails(db)
    if not recipients:
        return 0
    start = today - timedelta(days=WEEKLY_WINDOW_DAYS - 1)
    iso = today.isocalendar()
    week = f"{iso[0]}-W{iso[1]:02d}"
    summary = await collect_summary(db, today)
    context: dict[str, Any] = {
        "startDate": start.isoformat(),
        "endDate": today.isoformat(),
        "week": week,
        "totalAssets": summary["totalAssets"],
        "newAssets": summary["newAssets7Days"],
        "warrantyExpiring30": summary["warrantyExpiring30"],
        "maintenanceDue30": summary["maintenanceDue30"],
        "approvalsPending": summary["approvalsPending"],
        "disposalsPending": summary["disposalsPending"],
        "stocktakeDiffs": summary["stocktakeDiffs"],
        "overdueReturns": summary["overdueReturns"],
        "systemName": settings.PROJECT_NAME,
    }
    queued = 0
    for addr in recipients:
        row = await email_service.enqueue(
            db,
            template_key="weekly_digest",
            to_addr=addr,
            context=context,
            biz_type="digest",
            dedup_key=_dedup_key("weekly_digest", None, addr, week) if dedup else None,
            force=force,
        )
        queued += 1 if row is not None else 0
    return queued
