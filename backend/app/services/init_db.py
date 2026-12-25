"""First-boot bootstrap.

Schema creation is Alembic's job; this module only seeds reference data and the
initial administrator. It is idempotent and never modifies existing rows.
"""
from __future__ import annotations

import logging
import secrets
import string

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import AsyncSessionLocal
from app.core.rbac import ROLE_DEFINITIONS
from app.core.security import hash_password
from app.models.approval_flow import ApprovalFlow
from app.models.models import Category, Department, Supplier, User
from app.models.notification import NotificationSetting
from app.models.rbac import Role
from app.models.system_settings import SystemSettings
from app.services.purchase_service import BIZ_TYPE, DEFAULT_FLOW_CODE

logger = logging.getLogger(__name__)

# Event keys shared with the notification service and the settings UI.
DEFAULT_NOTIFICATION_EVENTS: dict[str, bool] = {
    "approval_pending": True,
    "approval_result": True,
    "warranty_expiring": True,
    "maintenance_due": True,
    "stocktake_diff": True,
    "disposal_pending": True,
    "daily_digest": False,
    "weekly_digest": True,
}

# Transaction-level advisory lock so that several Gunicorn workers starting at the
# same time cannot each create an administrator or duplicate reference rows.
BOOTSTRAP_LOCK_KEY = 0x4954415353455431


def generate_initial_password() -> str:
    """Random password that satisfies the policy (3 character classes)."""
    alphabet = string.ascii_letters + string.digits
    body = "".join(secrets.choice(alphabet) for _ in range(16))
    return f"{body}Aa1!"


async def seed_roles(db: AsyncSession) -> None:
    existing = {
        role.code: role for role in (await db.execute(select(Role))).scalars().all()
    }
    for code, definition in ROLE_DEFINITIONS.items():
        role = existing.get(code)
        if role is None:
            db.add(
                Role(
                    code=code,
                    name=definition["name"],
                    description=definition["description"],
                    permissions=list(definition["permissions"]),
                    is_builtin=True,
                )
            )
            logger.info("创建内置角色 %s", code)
        elif role.is_builtin and list(role.permissions or []) != list(definition["permissions"]):
            role.permissions = list(definition["permissions"])
            logger.info("同步内置角色权限 %s", code)
    await db.flush()


async def seed_settings(db: AsyncSession) -> None:
    if await db.get(SystemSettings, 1) is None:
        db.add(SystemSettings(id=1))
        logger.info("初始化系统设置")
        await db.flush()


async def seed_notification_settings(db: AsyncSession) -> None:
    if await db.get(NotificationSetting, 1) is None:
        db.add(NotificationSetting(id=1, events=dict(DEFAULT_NOTIFICATION_EVENTS)))
        logger.info("初始化通知设置")
        await db.flush()


async def seed_default_flow(db: AsyncSession) -> None:
    result = await db.execute(
        select(ApprovalFlow).where(ApprovalFlow.flow_code == DEFAULT_FLOW_CODE)
    )
    if result.scalar_one_or_none() is None:
        db.add(
            ApprovalFlow(
                name="采购审批流（默认）",
                flow_code=DEFAULT_FLOW_CODE,
                applicable_to=BIZ_TYPE,
                steps=[{"step": 1, "role": "admin", "threshold": 0}],
                is_active=True,
            )
        )
        logger.info("创建默认采购审批流程")
        await db.flush()


async def ensure_admin(db: AsyncSession) -> None:
    """Create the first superuser. Never touches an existing account."""
    result = await db.execute(select(User).where(User.is_superuser.is_(True)).limit(1))
    if result.scalar_one_or_none() is not None:
        return

    password = settings.ADMIN_INIT_PASSWORD
    generated = False
    if not password:
        password = generate_initial_password()
        generated = True

    admin = User(
        username=settings.ADMIN_INIT_USERNAME,
        email=settings.ADMIN_INIT_EMAIL,
        full_name="系统管理员",
        hashed_password=hash_password(password),
        is_superuser=True,
        is_active=True,
        password_change_required=True,
    )
    db.add(admin)
    await db.flush()

    if generated:
        logger.warning(
            "已创建初始管理员 %s，初始密码（仅此一次显示）：%s —— 请立即登录并修改密码",
            settings.ADMIN_INIT_USERNAME,
            password,
        )
    else:
        logger.warning(
            "已使用 ADMIN_INIT_PASSWORD 创建初始管理员 %s，请登录后立即修改密码",
            settings.ADMIN_INIT_USERNAME,
        )


async def seed_demo_data(db: AsyncSession) -> None:
    categories = [
        ("计算机设备", "COMPUTER", "台式机、笔记本、服务器等"),
        ("网络设备", "NETWORK", "路由器、交换机、防火墙等"),
        ("办公设备", "OFFICE", "打印机、扫描仪、投影仪等"),
        ("软件资产", "SOFTWARE", "操作系统、应用软件等"),
        ("存储设备", "STORAGE", "硬盘、U盘、存储阵列等"),
    ]
    for name, code, description in categories:
        exists = await db.execute(select(Category.id).where(Category.code == code))
        if exists.scalar_one_or_none() is None:
            db.add(Category(name=name, code=code, description=description))

    departments = [
        ("技术部", "TECH", "负责技术研发和系统维护"),
        ("市场部", "MARKETING", "负责市场推广和品牌建设"),
        ("销售部", "SALES", "负责产品销售和客户维护"),
        ("财务部", "FINANCE", "负责财务管理和成本控制"),
        ("人力资源部", "HR", "负责人员招聘和培训"),
    ]
    for name, code, description in departments:
        exists = await db.execute(select(Department.id).where(Department.code == code))
        if exists.scalar_one_or_none() is None:
            db.add(Department(name=name, code=code, description=description))

    suppliers = [
        ("联想官方旗舰店", "LENOVO", "张经理", "400-100-1234", "business@lenovo.com"),
        ("戴尔官方商城", "DELL", "李经理", "400-888-8555", "enterprise@dell.com"),
        ("华为企业业务", "HUAWEI", "王经理", "400-822-9999", "enterprise@huawei.com"),
        ("思科官方", "CISCO", "John", "800-200-5555", "cn-sales@cisco.com"),
    ]
    for name, code, contact, phone, email in suppliers:
        exists = await db.execute(select(Supplier.id).where(Supplier.code == code))
        if exists.scalar_one_or_none() is None:
            db.add(
                Supplier(
                    name=name,
                    code=code,
                    contact_person=contact,
                    phone=phone,
                    email=email,
                )
            )
    await db.flush()
    logger.info("已写入演示数据（SEED_DEMO_DATA=true）")


async def bootstrap() -> None:
    """Seed reference data. Safe to run on every start."""
    async with AsyncSessionLocal() as db:
        try:
            bind = db.bind
            if bind is not None and bind.dialect.name == "postgresql":
                # Serialise concurrent workers; released on commit/rollback.
                await db.execute(
                    text("SELECT pg_advisory_xact_lock(:key)"), {"key": BOOTSTRAP_LOCK_KEY}
                )
            await seed_roles(db)
            await seed_settings(db)
            await seed_notification_settings(db)
            await seed_default_flow(db)
            await ensure_admin(db)
            if settings.SEED_DEMO_DATA:
                await seed_demo_data(db)
            await db.commit()
        except Exception:
            await db.rollback()
            logger.exception("初始化数据失败")
            raise
