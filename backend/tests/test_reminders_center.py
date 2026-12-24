"""GET /api/v1/reminders/center: permission gating, group shape and isolation.

The endpoint runs many queries; `RuleSession` answers each one by inspecting the
compiled SQL, so the test can assert on the assembled payload without a database.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

from sqlalchemy.exc import SQLAlchemyError

from app.api.v1.endpoints import reminders
from app.core.rbac import PermissionContext
from app.models.approval_instance import ApprovalInstance
from app.models.lifecycle import AssetDisposal, Stocktake
from app.models.maintenance_log import AssetMaintenanceLog
from app.models.models import Asset, AssetStatus, AssetTransferLog

TODAY = datetime.now(timezone.utc).date()
GROUP_TYPES = [
    "warranty",
    "maintenance",
    "approvals",
    "disposals",
    "stocktakes",
    "overdueReturns",
    "idle",
]
ALL_PERMISSIONS = frozenset(
    {
        "maintenance:read",
        "approvals:read",
        "disposals:read",
        "stocktakes:read",
        "transfers:read",
        "assets:read",
    }
)


# --------------------------------------------------------------------------- #
# Fake session dispatching on the compiled SQL
# --------------------------------------------------------------------------- #
class _Scalars:
    def __init__(self, rows):
        self._rows = list(rows)

    def all(self):
        return list(self._rows)


class _Result:
    def __init__(self, rows):
        self._rows = list(rows)

    def all(self):
        return list(self._rows)

    def scalars(self):
        return _Scalars(self._rows)


class _Nested:
    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False  # a failing query must reach the caller's except block


class RuleSession:
    """Each rule is ``(predicate(sql, params), value | Exception)``."""

    def __init__(self, scalar_rules=None, execute_rules=None):
        self.scalar_rules = list(scalar_rules or [])
        self.execute_rules = list(execute_rules or [])
        self.scalar_log: list[tuple[str, dict]] = []
        self.execute_log: list[tuple[str, dict]] = []

    @staticmethod
    def _describe(stmt, params=None):
        if params is not None:
            return str(stmt), dict(params)
        try:
            compiled = stmt.compile()
            return str(compiled), dict(compiled.params)
        except Exception:
            return str(stmt), {}

    @staticmethod
    def _resolve(rules, sql, binds):
        for predicate, value in rules:
            if predicate(sql, binds):
                if isinstance(value, Exception):
                    raise value
                return value, True
        return None, False

    async def scalar(self, stmt, params=None):
        sql, binds = self._describe(stmt, params)
        self.scalar_log.append((sql, binds))
        value, _found = self._resolve(self.scalar_rules, sql, binds)
        return value

    async def execute(self, stmt, *args, **kwargs):
        sql, binds = self._describe(stmt)
        self.execute_log.append((sql, binds))
        value, found = self._resolve(self.execute_rules, sql, binds)
        return _Result(value if found else [])

    def begin_nested(self):
        return _Nested()

    def scalar_sql(self) -> list[str]:
        return [sql for sql, _ in self.scalar_log]

    def execute_sql(self) -> list[str]:
        return [sql for sql, _ in self.execute_log]


def make_ctx(permissions=(), *, unrestricted=True, user_id=1, is_superuser=False) -> PermissionContext:
    return PermissionContext(
        user_id=user_id,
        is_superuser=is_superuser,
        roles=("admin",) if is_superuser else (),
        permissions=frozenset(permissions),
        unrestricted=unrestricted,
        department_ids=frozenset(),
    )


def by_type(payload: dict) -> dict:
    return {group["type"]: group for group in payload["groups"]}


def has_date(binds: dict, value: date) -> bool:
    return any(bound == value for bound in binds.values())


# --------------------------------------------------------------------------- #
# Gating
# --------------------------------------------------------------------------- #
async def test_callers_without_permissions_see_seven_empty_groups_and_no_queries():
    session = RuleSession()
    payload = await reminders.get_reminder_center(db=session, ctx=make_ctx())

    assert [group["type"] for group in payload["groups"]] == GROUP_TYPES
    assert all(group["items"] == [] for group in payload["groups"])
    assert all(group["total"] == 0 and group["truncated"] is False for group in payload["groups"])
    assert payload["summary"] == {
        "warranty7": 0,
        "warranty30": 0,
        "maintenance30": 0,
        "approvalsPending": 0,
        "disposalsPending": 0,
        "stocktakeDiffs": 0,
        "overdueReturns": 0,
        "idleOver90": 0,
    }
    assert session.scalar_log == []
    assert session.execute_log == []


async def test_asset_reader_only_triggers_the_idle_group():
    session = RuleSession()
    payload = await reminders.get_reminder_center(
        db=session, ctx=make_ctx({"assets:read"})
    )

    assert [group["type"] for group in payload["groups"]] == GROUP_TYPES
    assert all(group["items"] == [] for group in payload["groups"])
    # only the idle-over-90-days query ran (its "idle since" is a coalesce)
    assert len(session.execute_log) == 1
    assert "coalesce" in session.execute_sql()[0].lower()
    assert all("coalesce" in sql.lower() for sql in session.scalar_sql())
    assert "count(asset_disposals.id)" not in " ".join(session.scalar_sql())


# --------------------------------------------------------------------------- #
# Full payload
# --------------------------------------------------------------------------- #
def _full_session(regclass=True) -> RuleSession:
    asset = Asset(
        id=1,
        name="ThinkPad X1",
        asset_code="IT-0001",
        status=AssetStatus.IN_USE,
        warranty_expire_date=TODAY + timedelta(days=5),
        department_id=2,
    )
    log = AssetMaintenanceLog(
        id=11,
        asset_id=1,
        maintenance_type="年度巡检",
        maintenance_date=TODAY - timedelta(days=300),
        next_maintenance_date=TODAY + timedelta(days=3),
        vendor="联想服务",
    )
    instance = ApprovalInstance(
        id=21,
        instance_no="APR-2026-00001",
        biz_type="purchase_request",
        biz_id=5,
        applicant_id=2,
        applicant_name="张三",
        current_step=1,
        total_steps=2,
        status="pending",
        created_at=datetime(2026, 12, 20, 9, 0, tzinfo=timezone.utc),
    )
    disposal = AssetDisposal(
        id=31,
        asset_id=1,
        status="pending",
        reason="主板损坏",
        requested_by=2,
        created_at=datetime(2026, 12, 21, 9, 0, tzinfo=timezone.utc),
    )
    stocktake = Stocktake(
        id=41,
        code="ST-2026-001",
        name="2026 年中盘点",
        status="completed",
        scope_type="all",
    )
    transfer = AssetTransferLog(
        id=51,
        asset_id=1,
        transfer_type="assign",
        to_user_id=3,
        expected_return_date=TODAY - timedelta(days=4),
        returned_at=None,
        operator_id=1,
    )

    scalar_rules = [
        (
            lambda sql, binds: "to_regclass" in sql.lower()
            and binds.get("qualified") == "public.asset_disposals",
            "public.asset_disposals" if regclass else None,
        ),
        (
            lambda sql, binds: "to_regclass" in sql.lower()
            and binds.get("qualified") == "public.stocktakes",
            "public.stocktakes" if regclass else None,
        ),
        (
            lambda sql, binds: "count(assets.id)" in sql
            and "warranty_expire_date" in sql
            and has_date(binds, TODAY + timedelta(days=30)),
            25,
        ),
        (
            lambda sql, binds: "count(assets.id)" in sql
            and "warranty_expire_date" in sql
            and has_date(binds, TODAY + timedelta(days=7)),
            3,
        ),
        (lambda sql, binds: "count(asset_maintenance_logs.id)" in sql, 1),
        (lambda sql, binds: "count(approval_instances.id)" in sql, 1),
        (lambda sql, binds: "count(asset_disposals.id)" in sql, 1),
        (lambda sql, binds: "count(asset_transfer_logs.id)" in sql, 1),
        (lambda sql, binds: "coalesce" in sql.lower() and "count(assets.id)" in sql, 0),
    ]

    execute_rules = [
        (
            # the asset list query orders by the expiry date; the idle query also
            # selects that column, so the ORDER BY is what tells them apart.
            lambda sql, binds: "FROM assets" in sql
            and "ORDER BY assets.warranty_expire_date" in sql,
            [asset],
        ),
        (
            lambda sql, binds: "FROM asset_maintenance_logs" in sql,
            [(log, asset)],
        ),
        (
            lambda sql, binds: "FROM purchase_requests" in sql,
            [(5, "采购笔记本")],
        ),
        (
            lambda sql, binds: "FROM approval_instances" in sql,
            [instance],
        ),
        (
            lambda sql, binds: "FROM asset_disposals" in sql,
            [(disposal, "IT-0001", "ThinkPad X1")],
        ),
        (
            lambda sql, binds: "FROM stocktakes" in sql,
            [(stocktake, 30, 4, 2)],
        ),
        (
            lambda sql, binds: "FROM asset_transfer_logs" in sql,
            [(transfer, "IT-0001", "ThinkPad X1", "李四", "lisi")],
        ),
    ]
    return RuleSession(scalar_rules=scalar_rules, execute_rules=execute_rules)


async def test_full_reminder_centre_payload_shape_and_numbers():
    session = _full_session()
    payload = await reminders.get_reminder_center(
        db=session, ctx=make_ctx(ALL_PERMISSIONS, is_superuser=True)
    )

    assert payload["summary"] == {
        "warranty7": 3,
        "warranty30": 25,
        "maintenance30": 1,
        "approvalsPending": 1,
        "disposalsPending": 1,
        "stocktakeDiffs": 6,
        "overdueReturns": 1,
        "idleOver90": 0,
    }
    assert [group["type"] for group in payload["groups"]] == GROUP_TYPES
    groups = by_type(payload)

    warranty = groups["warranty"]
    assert warranty["total"] == 25
    assert warranty["truncated"] is True  # 25 > 20 items
    assert len(warranty["items"]) == 1
    assert warranty["items"][0] == {
        "id": 1,
        "name": "ThinkPad X1",
        "assetCode": "IT-0001",
        "warrantyExpireDate": (TODAY + timedelta(days=5)).isoformat(),
        "daysRemaining": 5,
        "status": "in_use",
    }

    maintenance = groups["maintenance"]
    assert maintenance["total"] == 1 and maintenance["truncated"] is False
    assert maintenance["items"][0]["maintenanceType"] == "年度巡检"
    assert maintenance["items"][0]["nextMaintenanceDate"] == (TODAY + timedelta(days=3)).isoformat()
    assert maintenance["items"][0]["daysRemaining"] == 3
    assert maintenance["items"][0]["lastMaintenanceVendor"] == "联想服务"

    approvals = groups["approvals"]
    assert approvals["items"][0] == {
        "id": 21,
        "instanceNo": "APR-2026-00001",
        "bizType": "purchase_request",
        "bizId": 5,
        "bizTitle": "采购笔记本",
        "applicantName": "张三",
        "currentStep": 1,
        "totalSteps": 2,
        "status": "pending",
        "createdAt": "2026-12-20T09:00:00+00:00",
    }

    disposals = groups["disposals"]
    assert disposals["total"] == 1 and disposals["truncated"] is False
    assert disposals["items"][0] == {
        "id": 31,
        "assetId": 1,
        "assetCode": "IT-0001",
        "assetName": "ThinkPad X1",
        "status": "pending",
        "reason": "主板损坏",
        "requestedBy": 2,
        # 假会话里没有用户表数据，姓名解析不到时为 None（真实库由流程验收覆盖）
        "requestedByName": None,
        "createdAt": "2026-12-21T09:00:00+00:00",
    }

    stocktakes = groups["stocktakes"]
    assert stocktakes["total"] == 1 and stocktakes["truncated"] is False
    assert stocktakes["items"][0] == {
        "stocktakeId": 41,
        "code": "ST-2026-001",
        "name": "2026 年中盘点",
        "status": "completed",
        "totalCount": 30,
        "diffCount": 6,
        "missingCount": 4,
        "movedCount": 2,
    }

    overdue = groups["overdueReturns"]
    assert overdue["total"] == 1 and overdue["truncated"] is False
    assert overdue["items"][0] == {
        "id": 51,
        "assetId": 1,
        "assetCode": "IT-0001",
        "assetName": "ThinkPad X1",
        "borrowerName": "李四",
        "expectedReturnDate": (TODAY - timedelta(days=4)).isoformat(),
        "overdueDays": 4,
        "transferType": "assign",
    }

    idle = groups["idle"]
    assert idle["items"] == [] and idle["total"] == 0 and idle["truncated"] is False

    # group shape is stable and every key is camelCase (frontend rewrites snake_case)
    for group in payload["groups"]:
        assert set(group) == {"type", "items", "total", "truncated"}
        assert "_" not in group["type"]
        for item in group["items"]:
            assert all("_" not in key for key in item)


async def test_inactive_and_scoped_groups_do_not_crash_when_their_tables_are_missing():
    session = _full_session(regclass=False)
    payload = await reminders.get_reminder_center(
        db=session, ctx=make_ctx(ALL_PERMISSIONS, is_superuser=True)
    )
    groups = by_type(payload)

    assert groups["disposals"]["items"] == []
    assert groups["stocktakes"]["items"] == []
    assert payload["summary"]["disposalsPending"] == 0
    assert payload["summary"]["stocktakeDiffs"] == 0
    assert "count(asset_disposals.id)" not in " ".join(session.scalar_sql())
    # the groups whose tables do exist still carry data
    assert groups["approvals"]["items"]


async def test_a_failing_group_is_empty_and_does_not_break_the_rest():
    session = _full_session()
    session.execute_rules.insert(
        0,
        (
            lambda sql, binds: "FROM asset_maintenance_logs" in sql,
            SQLAlchemyError("relation does not exist"),
        ),
    )
    session.scalar_rules.insert(
        0,
        (
            lambda sql, binds: "count(asset_maintenance_logs.id)" in sql,
            SQLAlchemyError("relation does not exist"),
        ),
    )
    payload = await reminders.get_reminder_center(
        db=session, ctx=make_ctx(ALL_PERMISSIONS, is_superuser=True)
    )
    groups = by_type(payload)
    assert groups["maintenance"]["items"] == []
    assert payload["summary"]["maintenance30"] == 0
    assert groups["warranty"]["items"]  # the next group still ran
    assert groups["approvals"]["items"]

    assert payload["summary"]["warranty30"] == 25


async def test_scoped_caller_only_lists_scoped_stocktakes():
    session = _full_session()
    # a scoped caller without departments matches nothing -> script an empty result
    session.execute_rules.insert(0, (lambda sql, binds: "FROM stocktakes" in sql, []))
    payload = await reminders.get_reminder_center(
        db=session,
        ctx=make_ctx({"stocktakes:read"}, unrestricted=False, user_id=7),
    )
    stocktake_sql = [sql for sql in session.execute_sql() if "FROM stocktakes" in sql]
    assert stocktake_sql, "the stocktakes query should have run"
    assert "stocktakes.scope_type" in stocktake_sql[0]
    assert "false" in stocktake_sql[0].lower()
    assert by_type(payload)["stocktakes"]["items"] == []
    assert payload["summary"]["stocktakeDiffs"] == 0
