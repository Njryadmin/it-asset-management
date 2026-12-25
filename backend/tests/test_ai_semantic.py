"""Semantic layer with a fake DB session (no real database)."""
from __future__ import annotations

import asyncio
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from types import SimpleNamespace

from sqlalchemy.dialects import postgresql

from app.core.rbac import ALL_PERMISSIONS, PermissionContext
from app.models import AssetStatus, PurchaseRequestStatus
from app.services.ai import intent, semantic


class FakeResult:
    def __init__(self, rows=None, scalar=None):
        self._rows = list(rows) if rows is not None else []
        self._scalar = scalar

    def all(self):
        return list(self._rows)

    def one(self):
        if not self._rows:
            raise AssertionError("FakeResult.one() 没有数据")
        return self._rows[0]

    def first(self):
        return self._rows[0] if self._rows else None

    def scalar_one(self):
        return self._scalar if self._scalar is not None else self._rows[0][0]

    def scalar(self):
        return self._scalar if self._scalar is not None else (self._rows[0][0] if self._rows else None)

    def scalars(self):
        return _FakeScalars(self._rows)


class _FakeScalars:
    def __init__(self, rows):
        self._rows = rows

    def all(self):
        return list(self._rows)


class FakeSession:
    """Hands out preset results in order and records executed statements."""

    def __init__(self, results):
        self._results = list(results)
        self.executed = []

    async def execute(self, stmt, *args, **kwargs):
        self.executed.append(stmt)
        if not self._results:
            raise AssertionError("FakeSession 没有更多预设结果")
        item = self._results.pop(0)
        if isinstance(item, FakeResult):
            return item
        return FakeResult(rows=item)

    async def scalar(self, stmt, *args, **kwargs):
        result = await self.execute(stmt, *args, **kwargs)
        return result.scalar()


def _ctx(**overrides) -> PermissionContext:
    values = dict(
        user_id=1,
        is_superuser=True,
        roles=("admin",),
        permissions=ALL_PERMISSIONS,
        unrestricted=True,
        department_ids=frozenset(),
    )
    values.update(overrides)
    return PermissionContext(**values)


SCOPED_CTX = PermissionContext(
    user_id=9,
    is_superuser=False,
    roles=("dept_owner",),
    permissions=frozenset({"ai:use", "assets:read"}),
    unrestricted=False,
    department_ids=frozenset({1}),
)


def _asset(**overrides) -> SimpleNamespace:
    base = dict(
        asset_code="IT-0001",
        name="ThinkPad X1",
        serial_number="SN123",
        status=AssetStatus.IN_USE,
        warranty_expire_date=None,
        purchase_date=date(2025, 1, 10),
        purchase_price=Decimal("8000.00"),
        brand="联想",
        model="X1",
        location="IT机房",
        assigned_to=None,
        updated_at=None,
        created_at=datetime(2025, 1, 10, tzinfo=timezone.utc),
    )
    base.update(overrides)
    return SimpleNamespace(**base)


def _assert_camel_case_consistency(result: dict) -> None:
    """Row keys must equal ``columns[].key`` exactly (no extras, no omissions)."""
    column_keys = [item["key"] for item in result["columns"]]
    assert not [key for key in column_keys if "_" in key], column_keys
    for row in result["rows"]:
        assert list(row.keys()) == column_keys, (list(row.keys()), column_keys)
        assert not [key for key in row if "_" in key], list(row)


# --------------------------------------------------------------------------- #
# Registry / dispatch
# --------------------------------------------------------------------------- #
def test_registry_covers_every_intent():
    assert set(semantic.QUERIES) == set(intent.INTENT_DESCRIPTIONS)
    assert semantic.METRICS and semantic.DIMENSIONS


def test_every_query_compiles_for_postgresql():
    """Every hand-written statement must compile with the PostgreSQL dialect."""
    now = datetime.now(timezone.utc)
    dialect = postgresql.dialect()

    class CompilingSession(FakeSession):
        async def execute(self, stmt, *args, **kwargs):
            stmt.compile(dialect=dialect)
            return await super().execute(stmt, *args, **kwargs)

    asset = _asset(
        status=AssetStatus.IN_USE,
        warranty_expire_date=date(2026, 1, 1),
        updated_at=now,
    )
    log = SimpleNamespace(
        created_at=now,
        biz_type="assets",
        action="UPDATE",
        asset_code="IT-0001",
        actor_name="张三",
        change_summary="更新资产",
    )
    results = {
        "warranty_expiring": [[(1, Decimal("1"))], [(asset, "c", "d")]],
        "maintenance_due": [
            [(1,)],
            [(SimpleNamespace(
                maintenance_type="t",
                next_maintenance_date=date(2026, 1, 1),
                vendor="v",
                cost=Decimal("1"),
            ), asset, "d")],
        ],
        "idle_assets": [[(1, Decimal("1"))], [(asset, "c", "d")]],
        "assets_by_department": [[(1, "d", 1, Decimal("1"))], [(1, 2)]],
        "asset_value": [[(1, Decimal("1"), 1, Decimal("1"))], [("c", 1, Decimal("1"))], [(Decimal("1"), 1)]],
        "purchase_summary": [
            [(1, Decimal("1"), Decimal("1"), Decimal("1"))],
            [(PurchaseRequestStatus.PENDING, 1, Decimal("1"))],
        ],
        "recent_changes": [[(1,)], [log]],
        "overdue_returns": [
            [(1,)],
            [(SimpleNamespace(transfer_type="assign", expected_return_date=date(2026, 1, 1), reason="r"),
              "IT-1", "n", "d", "u", "u")],
        ],
        "stocktake_diff": [
            [(1, 1, 0)],
            [(SimpleNamespace(expected_status="in_use", actual_status="missing", result="missing",
                              note=None, checked_at=None), "ST", "n", "in_progress", "IT-1", "n", "d")],
        ],
        "disposal_pending": [
            [(1, Decimal("1"), now)],
            [(SimpleNamespace(status="pending", reason="r", residual_value=Decimal("1"), created_at=now),
              "IT-1", "n", "d", "u", "u")],
        ],
        "top_suppliers": [[(1, "s", 1, Decimal("1"))]],
        "count_by_status": [[(AssetStatus.IN_USE, 1, Decimal("1"))]],
        "search_assets": [[(1,)], [(asset, "c", "d", "u", "u")]],
    }
    assert set(results) == set(semantic.QUERIES)
    params = {"keyword": "A", "days": 30, "valueMode": "net", "idleDays": 90}
    for intent_name, queue in results.items():
        db = CompilingSession(queue)
        result = asyncio.run(
            semantic.run_query(db, _ctx(), intent_name, params, max_rows=5)
        )
        assert result["rowCount"] >= 0, intent_name
        _assert_camel_case_consistency(result)


def test_unknown_intent_returns_empty_result_without_querying():
    db = FakeSession([])
    result = asyncio.run(semantic.run_query(db, _ctx(), "no_such_intent"))
    assert result["rows"] == []
    assert result["rowCount"] == 0
    assert result["truncated"] is False
    assert result["explanation"]
    assert db.executed == []


def test_row_limit_defaults_and_caps():
    assert semantic.row_limit(None) == max(1, min(int(semantic.settings.AI_MAX_ROWS), 5000))
    assert semantic.row_limit(10) == 10
    assert semantic.row_limit(0) == 1
    assert semantic.row_limit(999999) == 5000
    assert semantic.row_limit("bad") == max(1, min(int(semantic.settings.AI_MAX_ROWS), 5000))


# --------------------------------------------------------------------------- #
# Scope
# --------------------------------------------------------------------------- #
def test_unrestricted_context_needs_no_scope_query():
    db = FakeSession([])
    conditions = asyncio.run(semantic.asset_base_conditions(db, _ctx()))
    assert len(conditions) == 1
    assert db.executed == []


def test_scoped_context_adds_a_scope_condition():
    db = FakeSession([[(1,), (2,)]])  # department_scope_ids CTE result
    conditions = asyncio.run(semantic.asset_base_conditions(db, SCOPED_CTX))
    assert len(conditions) == 2
    assert "department_id" in str(conditions[1])


def test_scoped_caller_cannot_see_audit_logs_of_other_departments():
    db = FakeSession(
        [
            [(1,)],  # department_scope_ids
            FakeResult(rows=[(0,)]),  # count
            FakeResult(rows=[]),  # rows
        ]
    )
    result = asyncio.run(
        semantic.run_query(db, SCOPED_CTX, "recent_changes", {"days": 7}, max_rows=10)
    )
    assert result["rowCount"] == 0
    count_statement = str(db.executed[1])
    assert "audit_logs.asset_code IN" in count_statement
    assert "department_id IN" in count_statement


# --------------------------------------------------------------------------- #
# Queries
# --------------------------------------------------------------------------- #
def test_count_by_status_returns_camel_case_rows_and_ratios():
    db = FakeSession(
        [[
            (AssetStatus.IN_USE, 3, Decimal("3000.00")),
            (AssetStatus.IDLE, 1, Decimal("500.00")),
        ]]
    )
    result = asyncio.run(semantic.run_query(db, _ctx(), "count_by_status", {}, max_rows=10))
    _assert_camel_case_consistency(result)
    assert result["rowCount"] == 2
    assert result["truncated"] is False
    first, second = result["rows"]
    # The raw enum key `status` is not a declared column, so it must be projected away.
    assert list(first.keys()) == ["statusLabel", "count", "ratio", "totalValue"]
    assert "status" not in first
    assert first["statusLabel"] == "在用"
    assert first["count"] == 3 and first["ratio"] == 75.0 and first["totalValue"] == 3000.0
    assert second["ratio"] == 25.0 and second["statusLabel"] == "闲置"
    assert {"label": "资产总数", "value": 4} in result["metrics"]
    assert "共 4 台资产" in result["answer"]
    assert "scrapped" in result["explanation"]


def test_count_by_status_projection_regression_for_how_many_assets():
    """Acceptance regression: 「一共有多少资产？」 rows must not carry an undeclared key."""
    parsed = intent.parse_question("一共有多少资产？", today=date(2026, 3, 15))
    assert parsed.intent == "count_by_status"

    db = FakeSession(
        [[
            (AssetStatus.IN_USE, 2, Decimal("2000.00")),
            (AssetStatus.IDLE, 1, Decimal("1000.00")),
            (AssetStatus.SCRAPPED, 1, Decimal("500.00")),
        ]]
    )
    result = asyncio.run(semantic.run_query(db, _ctx(), parsed.intent, parsed.params, max_rows=50))
    column_keys = [item["key"] for item in result["columns"]]
    assert column_keys == ["statusLabel", "count", "ratio", "totalValue"]
    for row in result["rows"]:
        assert list(row.keys()) == column_keys
        assert "status" not in row
    assert [row["statusLabel"] for row in result["rows"]] == ["在用", "闲置", "已报废"]
    assert [row["ratio"] for row in result["rows"]] == [50.0, 25.0, 25.0]
    assert {"label": "资产总数", "value": 4} in result["metrics"]


def test_warranty_expiring_rows_and_answer():
    today = datetime.now(timezone.utc).date()
    expire = today + timedelta(days=5)
    db = FakeSession(
        [
            FakeResult(rows=[(2, Decimal("16000.00"))]),
            FakeResult(
                rows=[
                    (
                        _asset(warranty_expire_date=expire, status=AssetStatus.IN_USE),
                        "笔记本电脑",
                        "技术部",
                    ),
                    (
                        _asset(asset_code="IT-0002", name="MacBook", warranty_expire_date=today + timedelta(days=20)),
                        "笔记本电脑",
                        "财务部",
                    ),
                ]
            ),
        ]
    )
    result = asyncio.run(
        semantic.run_query(db, _ctx(), "warranty_expiring", {"days": 30}, max_rows=10)
    )
    _assert_camel_case_consistency(result)
    assert result["rowCount"] == 2 and result["truncated"] is False
    row = result["rows"][0]
    assert row["assetCode"] == "IT-0001"
    assert row["categoryName"] == "笔记本电脑"
    assert row["departmentName"] == "技术部"
    assert row["statusLabel"] == "在用"
    assert row["warrantyExpireDate"] == expire.isoformat()
    assert row["daysRemaining"] == 5
    assert row["purchasePrice"] == 8000.0
    assert "2 台" in result["answer"]
    assert "30 天" in result["explanation"]
    assert {"label": "资产数", "value": 2} in result["metrics"]


def test_warranty_expiring_expired_only_uses_lookback():
    db = FakeSession(
        [
            FakeResult(rows=[(0, Decimal("0"))]),
            FakeResult(rows=[]),
        ]
    )
    result = asyncio.run(
        semantic.run_query(
            db, _ctx(), "warranty_expiring", {"expiredOnly": True, "days": 30}, max_rows=10
        )
    )
    assert result["rows"] == []
    assert "已过保" in result["answer"] or "没有" in result["answer"]
    assert "365" in result["explanation"]


def test_idle_assets_threshold_and_truncation():
    now = datetime.now(timezone.utc)
    db = FakeSession(
        [
            FakeResult(rows=[(2, Decimal("5000.00"))]),
            FakeResult(
                rows=[(_asset(status=AssetStatus.IDLE, updated_at=now - timedelta(days=120)), "笔记本电脑", "技术部")]
            ),
        ]
    )
    result = asyncio.run(
        semantic.run_query(db, _ctx(), "idle_assets", {"idleDays": 90}, max_rows=10)
    )
    _assert_camel_case_consistency(result)
    assert result["rowCount"] == 1
    assert result["truncated"] is True  # total 2 > returned 1
    assert result["rows"][0]["idleDays"] in (119, 120)
    assert "90 天" in result["answer"]
    assert {"label": "闲置资产数", "value": 2} in result["metrics"]


def test_assets_by_department_per_capita_and_unassigned_bucket():
    db = FakeSession(
        [
            [
                (1, "技术部", 4, Decimal("40000.00")),
                (None, None, 1, Decimal("1000.00")),
            ],
            [(1, 2)],
        ]
    )
    result = asyncio.run(
        semantic.run_query(db, _ctx(), "assets_by_department", {}, max_rows=10)
    )
    _assert_camel_case_consistency(result)
    tech, unassigned = result["rows"]
    assert tech == {
        "departmentName": "技术部",
        "assetCount": 4,
        "totalValue": 40000.0,
        "headcount": 2,
        "perCapita": 2.0,
    }
    assert "departmentId" not in tech  # undeclared id columns are projected away
    assert unassigned["departmentName"] == "未分配部门"
    assert unassigned["headcount"] is None and unassigned["perCapita"] is None
    assert {"label": "资产总数", "value": 5} in result["metrics"]
    assert "技术部" in result["answer"]


def test_purchase_summary_uses_status_labels():
    db = FakeSession(
        [
            FakeResult(rows=[(3, Decimal("1000.00"), Decimal("800.00"), Decimal("1800.00"))]),
            FakeResult(
                rows=[
                    (PurchaseRequestStatus.PENDING, 2, Decimal("1200.00")),
                    (PurchaseRequestStatus.PURCHASED, 1, Decimal("600.00")),
                ]
            ),
        ]
    )
    result = asyncio.run(
        semantic.run_query(db, _ctx(), "purchase_summary", {"days": 30}, max_rows=10)
    )
    _assert_camel_case_consistency(result)
    assert "status" not in result["rows"][0]  # raw enum value is not a declared column
    assert result["rows"][0]["statusLabel"] == "待审批"
    assert result["rows"][0]["amount"] == 1200.0
    assert {"label": "金额合计（元）", "value": 1800.0} in result["metrics"]
    assert "1800.00" in result["answer"]


def test_recent_changes_maps_audit_rows():
    created = datetime(2026, 3, 1, 8, 30, tzinfo=timezone.utc)
    log = SimpleNamespace(
        created_at=created,
        biz_type="assets",
        action="UPDATE",
        asset_code="IT-0001",
        actor_name="张三",
        change_summary="更新资产：ThinkPad X1",
    )
    db = FakeSession([FakeResult(rows=[(1,)]), FakeResult(rows=[log])])
    result = asyncio.run(
        semantic.run_query(db, _ctx(), "recent_changes", {"days": 7}, max_rows=10)
    )
    _assert_camel_case_consistency(result)
    row = result["rows"][0]
    assert row["createdAt"] == created.isoformat()
    assert row["bizTypeLabel"] == "资产"
    assert row["actionLabel"] == "更新"
    assert row["assetCode"] == "IT-0001"
    assert "张三" in result["answer"]


def test_overdue_returns_computes_overdue_days():
    today = datetime.now(timezone.utc).date()
    due = today - timedelta(days=10)
    log = SimpleNamespace(
        transfer_type="assign",
        expected_return_date=due,
        reason="外借演示",
    )
    db = FakeSession(
        [FakeResult(rows=[(1,)]), FakeResult(rows=[(log, "IT-0002", "投影仪", "技术部", "李四", "lisi")])]
    )
    result = asyncio.run(semantic.run_query(db, _ctx(), "overdue_returns", {}, max_rows=10))
    _assert_camel_case_consistency(result)
    row = result["rows"][0]
    assert row["overdueDays"] == 10
    assert row["borrowerName"] == "李四"
    assert row["transferTypeLabel"] == "领用"
    assert "逾期" in result["answer"]


def test_top_suppliers_orders_and_limits():
    db = FakeSession(
        [[(5, "联想", 3, Decimal("30000.00")), (6, "戴尔", 2, Decimal("20000.00"))]]
    )
    result = asyncio.run(
        semantic.run_query(db, _ctx(), "top_suppliers", {"limit": 5}, max_rows=10)
    )
    _assert_camel_case_consistency(result)
    assert result["rows"][0]["supplierName"] == "联想"
    assert result["rows"][0]["totalAmount"] == 30000.0
    assert {"label": "供应商数", "value": 2} in result["metrics"]
    assert "联想" in result["answer"]
    assert "前 5 名" in result["explanation"]


def test_search_assets_without_any_condition_does_not_query():
    db = FakeSession([])
    result = asyncio.run(semantic.run_query(db, _ctx(), "search_assets", {}, max_rows=10))
    assert result["rows"] == []
    assert result["rowCount"] == 0
    assert "请提供" in result["answer"]
    assert db.executed == []


def test_search_assets_reports_truncation_and_camel_case_keys():
    asset = _asset(
        status=AssetStatus.IDLE,
        purchase_date=date(2025, 1, 10),
        purchase_price=Decimal("8000.00"),
        brand="联想",
        model="X1",
        location="IT机房",
        serial_number="SN123",
    )
    db = FakeSession(
        [
            FakeResult(rows=[(5,)]),
            FakeResult(rows=[(asset, "笔记本电脑", "技术部", "张三", "zhangsan")]),
        ]
    )
    result = asyncio.run(
        semantic.run_query(db, _ctx(), "search_assets", {"keyword": "ThinkPad"}, max_rows=10)
    )
    _assert_camel_case_consistency(result)
    assert result["rowCount"] == 1
    assert result["truncated"] is True
    row = result["rows"][0]
    assert row["assetCode"] == "IT-0001"
    assert row["assigneeName"] == "张三"
    assert row["statusLabel"] == "闲置"
    assert row["purchaseDate"] == "2025-01-10"
    assert row["purchasePrice"] == 8000.0
    assert {"label": "匹配资产数", "value": 5} in result["metrics"]


def test_disposal_pending_and_stocktake_diff_and_maintenance_due_shapes():
    now = datetime.now(timezone.utc)
    disposal = SimpleNamespace(
        status="pending",
        reason="无法开机",
        residual_value=Decimal("200.00"),
        created_at=now - timedelta(days=4),
    )
    db = FakeSession(
        [
            FakeResult(rows=[(1, Decimal("200.00"), now - timedelta(days=4))]),
            FakeResult(rows=[(disposal, "IT-0003", "台式机", "技术部", "王五", "wangwu")]),
        ]
    )
    result = asyncio.run(
        semantic.run_query(db, _ctx(), "disposal_pending", {}, max_rows=10)
    )
    _assert_camel_case_consistency(result)
    assert result["rows"][0]["pendingDays"] in (3, 4)
    assert result["rows"][0]["requestedBy"] == "王五"
    assert {"label": "待审批报废申请数", "value": 1} in result["metrics"]

    # stocktake_diff
    item = SimpleNamespace(
        expected_status="in_use",
        actual_status="missing",
        result="missing",
        note=None,
        checked_at=now,
    )
    db = FakeSession(
        [
            FakeResult(rows=[(2, 1, 1)]),
            FakeResult(
                rows=[(item, "ST-2026-001", "年度盘点", "in_progress", "IT-0004", "显示器", "技术部")]
            ),
        ]
    )
    result = asyncio.run(semantic.run_query(db, _ctx(), "stocktake_diff", {}, max_rows=10))
    _assert_camel_case_consistency(result)
    row = result["rows"][0]
    assert row["stocktakeCode"] == "ST-2026-001"
    assert row["resultLabel"] == "盘亏"
    assert row["stocktakeStatusLabel"] == "进行中"
    assert {"label": "盘亏项数", "value": 1} in result["metrics"]

    # maintenance_due
    today = datetime.now(timezone.utc).date()
    mlog = SimpleNamespace(
        maintenance_type="季度保养",
        next_maintenance_date=today + timedelta(days=3),
        vendor="联想服务",
        cost=Decimal("300.00"),
    )
    db = FakeSession(
        [
            FakeResult(rows=[(1,)]),
            FakeResult(rows=[(mlog, _asset(), "技术部")]),
        ]
    )
    result = asyncio.run(
        semantic.run_query(db, _ctx(), "maintenance_due", {"days": 30}, max_rows=10)
    )
    _assert_camel_case_consistency(result)
    assert result["rows"][0]["daysRemaining"] == 3
    assert result["rows"][0]["maintenanceType"] == "季度保养"
    assert {"label": "待维保记录数", "value": 1} in result["metrics"]


def test_asset_value_gross_and_net_queries():
    db = FakeSession(
        [
            FakeResult(rows=[(4, Decimal("40000.00"), 3, Decimal("13333.33"))]),
            [( "笔记本电脑", 3, Decimal("36000.00")), ("服务器", 1, Decimal("4000.00"))],
        ]
    )
    result = asyncio.run(
        semantic.run_query(db, _ctx(), "asset_value", {"valueMode": "gross"}, max_rows=10)
    )
    _assert_camel_case_consistency(result)
    assert result["rows"][0]["categoryName"] == "笔记本电脑"
    assert {"label": "原值合计（元）", "value": 40000.0} in result["metrics"]
    assert all(item["label"] != "账面净值合计（元）" for item in result["metrics"])
    assert "40000.00" in result["answer"]

    net_db = FakeSession(
        [
            FakeResult(rows=[(4, Decimal("40000.00"), 3, Decimal("13333.33"))]),
            [("笔记本电脑", 3, Decimal("36000.00"))],
            FakeResult(rows=[(Decimal("25000.00"), 3)]),
        ]
    )
    net_result = asyncio.run(
        semantic.run_query(net_db, _ctx(), "asset_value", {"valueMode": "net"}, max_rows=10)
    )
    assert {"label": "账面净值合计（元）", "value": 25000.0} in net_result["metrics"]
    assert "25000.00" in net_result["answer"]
    assert "折旧快照" in net_result["explanation"]
