"""Advisory engine with a fake DB session (no real database)."""
from __future__ import annotations

import asyncio
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from types import SimpleNamespace

from app.core.rbac import ALL_PERMISSIONS, PermissionContext
from app.services.ai import advisor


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

    def scalar_one(self):
        return self._scalar if self._scalar is not None else self._rows[0][0]


class FakeSession:
    def __init__(self, results):
        self._results = list(results)
        self.executed = []

    async def execute(self, stmt, *args, **kwargs):
        self.executed.append(stmt)
        if not self._results:
            raise AssertionError("FakeSession 没有更多预设结果")
        item = self._results.pop(0)
        if isinstance(item, Exception):
            raise item
        if isinstance(item, FakeResult):
            return item
        return FakeResult(rows=item)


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


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _today() -> date:
    return _now().date()


CARD_KEYS = {"key", "severity", "title", "detail", "metric", "action"}


def _assert_card_shape(card: dict) -> None:
    assert set(card) == CARD_KEYS
    assert card["severity"] in {"info", "warning", "critical"}
    assert isinstance(card["metric"], int)
    assert card["action"]["type"] == "navigate"
    assert card["action"]["params"]["path"].startswith("/")


# --------------------------------------------------------------------------- #
# Individual checks
# --------------------------------------------------------------------------- #
def test_warranty_check_severity_and_action():
    today = _today()
    db = FakeSession([FakeResult(rows=[(2, 5, Decimal("50000.00"), today + timedelta(days=3))])])
    cards = asyncio.run(advisor._check_warranty(db, _ctx(), today))
    assert len(cards) == 1
    card = cards[0]
    _assert_card_shape(card)
    assert card["key"] == "warranty_expiring_30d"
    assert card["severity"] == "critical"  # 2 within 7 days
    assert card["metric"] == 5
    assert card["action"]["params"]["path"] == "/reminders"

    no_critical_db = FakeSession([FakeResult(rows=[(0, 3, Decimal("1000.00"), today + timedelta(days=20))])])
    warning_cards = asyncio.run(advisor._check_warranty(no_critical_db, _ctx(), today))
    assert warning_cards[0]["severity"] == "warning"

    empty_db = FakeSession([FakeResult(rows=[(0, 0, Decimal("0"), None)])])
    assert asyncio.run(advisor._check_warranty(empty_db, _ctx(), today)) == []


def test_idle_check():
    db = FakeSession([FakeResult(rows=[(3, Decimal("9000.00"))])])
    cards = asyncio.run(advisor._check_idle(db, _ctx(), _today()))
    _assert_card_shape(cards[0])
    assert cards[0]["key"] == "idle_over_90_days"
    assert cards[0]["severity"] == "warning"
    assert cards[0]["metric"] == 3
    assert cards[0]["action"]["params"]["path"] == "/assets"
    assert "9000.00" in cards[0]["detail"]

    empty = FakeSession([FakeResult(rows=[(0, Decimal("0"))])])
    assert asyncio.run(advisor._check_idle(empty, _ctx(), _today())) == []


def test_overdue_returns_check_counts_days():
    today = _today()
    db = FakeSession([FakeResult(rows=[(2, today - timedelta(days=10))])])
    cards = asyncio.run(advisor._check_overdue_returns(db, _ctx(), today))
    _assert_card_shape(cards[0])
    assert cards[0]["key"] == "overdue_returns"
    assert cards[0]["severity"] == "critical"
    assert cards[0]["metric"] == 2
    assert "10 天" in cards[0]["detail"]
    assert cards[0]["action"]["params"]["path"] == "/asset-transfers"

    empty = FakeSession([FakeResult(rows=[(0, None)])])
    assert asyncio.run(advisor._check_overdue_returns(empty, _ctx(), today)) == []


def test_approval_backlog_check_combines_three_sources():
    now = _now()
    db = FakeSession(
        [
            FakeResult(rows=[(2, now - timedelta(days=2))]),  # pending purchase requests
            FakeResult(rows=[(1, now - timedelta(days=1))]),  # pending disposals
            FakeResult(rows=[(0, None)]),  # other pending approval instances
        ]
    )
    cards = asyncio.run(advisor._check_approval_backlog(db, _ctx(), _today()))
    _assert_card_shape(cards[0])
    assert cards[0]["key"] == "pending_approval_backlog"
    assert cards[0]["metric"] == 3
    assert cards[0]["severity"] == "warning"  # total < 10 and oldest < 7 days
    assert "采购申请 2 条" in cards[0]["detail"]
    assert "报废申请 1 条" in cards[0]["detail"]
    assert cards[0]["action"]["params"]["path"] == "/approvals"


def test_approval_backlog_escalates_when_old_or_large():
    now = _now()
    old_db = FakeSession(
        [
            FakeResult(rows=[(1, now - timedelta(days=9))]),
            FakeResult(rows=[(0, None)]),
            FakeResult(rows=[(0, None)]),
        ]
    )
    cards = asyncio.run(advisor._check_approval_backlog(old_db, _ctx(), _today()))
    assert cards[0]["severity"] == "critical"

    empty_db = FakeSession(
        [
            FakeResult(rows=[(0, None)]),
            FakeResult(rows=[(0, None)]),
            FakeResult(rows=[(0, None)]),
        ]
    )
    assert asyncio.run(advisor._check_approval_backlog(empty_db, _ctx(), _today())) == []


def test_stocktake_diff_check():
    db = FakeSession([FakeResult(rows=[(4, 1, 3)])])
    cards = asyncio.run(advisor._check_stocktake_diff(db, _ctx(), _today()))
    _assert_card_shape(cards[0])
    assert cards[0]["key"] == "stocktake_diff_pending"
    assert cards[0]["metric"] == 4
    assert "盘亏 1 项" in cards[0]["detail"]
    assert "位置变动 3 项" in cards[0]["detail"]

    empty = FakeSession([FakeResult(rows=[(0, 0, 0)])])
    assert asyncio.run(advisor._check_stocktake_diff(empty, _ctx(), _today())) == []


def test_maintenance_vs_residual_check():
    row = SimpleNamespace(
        asset_code="IT-0009",
        name="旧服务器",
        purchase_price=Decimal("5000.00"),
        salvage_rate=Decimal("5.00"),
        total_cost=Decimal("900.00"),
    )
    db = FakeSession([FakeResult(scalar=1), FakeResult(rows=[row])])
    cards = asyncio.run(advisor._check_maintenance_vs_residual(db, _ctx(), _today()))
    _assert_card_shape(cards[0])
    assert cards[0]["key"] == "maintenance_cost_exceeds_residual"
    assert cards[0]["severity"] == "warning"
    assert cards[0]["metric"] == 1
    assert "900.00" in cards[0]["detail"]
    assert "250.00" in cards[0]["detail"]  # 5000 * 5%
    assert cards[0]["action"]["params"]["query"] == {"keyword": "IT-0009"}

    empty = FakeSession([FakeResult(scalar=0)])
    assert asyncio.run(advisor._check_maintenance_vs_residual(empty, _ctx(), _today())) == []


def test_duplicates_check():
    db = FakeSession([FakeResult(rows=[("ThinkPad X1", "X1", 2), ("MacBook Pro", "", 3)])])
    cards = asyncio.run(advisor._check_duplicates(db, _ctx(), _today()))
    _assert_card_shape(cards[0])
    assert cards[0]["key"] == "duplicate_assets"
    assert cards[0]["severity"] == "info"
    assert cards[0]["metric"] == 2  # two groups
    assert "共 5 台" in cards[0]["detail"]
    assert "ThinkPad X1" in cards[0]["detail"]

    empty = FakeSession([FakeResult(rows=[])])
    assert asyncio.run(advisor._check_duplicates(empty, _ctx(), _today())) == []


def test_missing_fields_check_produces_one_card_per_gap():
    db = FakeSession([FakeResult(rows=[(2, 1, 0)])])
    cards = asyncio.run(advisor._check_missing_fields(db, _ctx(), _today()))
    assert [card["key"] for card in cards] == ["missing_serial_number", "missing_purchase_date"]
    for card in cards:
        _assert_card_shape(card)
        assert card["severity"] == "info"
    assert cards[0]["metric"] == 2
    assert cards[1]["metric"] == 1

    with_owner_gap = FakeSession([FakeResult(rows=[(0, 0, 4)])])
    owner_cards = asyncio.run(advisor._check_missing_fields(with_owner_gap, _ctx(), _today()))
    assert [card["key"] for card in owner_cards] == ["missing_assignee"]
    assert owner_cards[0]["metric"] == 4


# --------------------------------------------------------------------------- #
# Orchestration
# --------------------------------------------------------------------------- #
def _all_results(now: datetime, today: date) -> list:
    maintenance_row = SimpleNamespace(
        asset_code="IT-0009",
        name="旧服务器",
        purchase_price=Decimal("5000.00"),
        salvage_rate=Decimal("5.00"),
        total_cost=Decimal("900.00"),
    )
    return [
        # warranty
        FakeResult(rows=[(1, 3, Decimal("30000.00"), today + timedelta(days=2))]),
        # idle
        FakeResult(rows=[(2, Decimal("6000.00"))]),
        # overdue returns
        FakeResult(rows=[(1, today - timedelta(days=2))]),
        # approval backlog (3 statements)
        FakeResult(rows=[(1, now - timedelta(days=10))]),
        FakeResult(rows=[(1, now - timedelta(days=3))]),
        FakeResult(rows=[(0, None)]),
        # stocktake diff
        FakeResult(rows=[(2, 1, 1)]),
        # maintenance vs residual (count + rows)
        FakeResult(scalar=1),
        FakeResult(rows=[maintenance_row]),
        # duplicates
        FakeResult(rows=[("ThinkPad X1", "X1", 2)]),
        # missing fields
        FakeResult(rows=[(2, 1, 1)]),
    ]


def test_build_suggestions_sorts_by_severity_and_applies_limit():
    now = _now()
    today = now.date()
    db = FakeSession(_all_results(now, today))
    cards = asyncio.run(advisor.build_suggestions(db, _ctx(), limit=20))
    assert len(cards) == 10
    for card in cards:
        _assert_card_shape(card)
    severities = [card["severity"] for card in cards]
    order = {"critical": 0, "warning": 1, "info": 2}
    assert severities == sorted(severities, key=lambda item: order[item])
    assert severities[0] == "critical"
    # All statements went through the single session in order.
    assert len(db.executed) == 11

    limited_db = FakeSession(_all_results(now, today))
    limited = asyncio.run(advisor.build_suggestions(limited_db, _ctx(), limit=3))
    assert len(limited) == 3
    assert all(card["severity"] == "critical" for card in limited)


def test_build_suggestions_skips_a_failing_check_instead_of_failing_all():
    now = _now()
    today = now.date()
    results = _all_results(now, today)
    # First statement (warranty check) fails; the rest must still produce cards.
    db = FakeSession([RuntimeError("table unavailable"), *results[1:]])
    cards = asyncio.run(advisor.build_suggestions(db, _ctx(), limit=20))
    keys = {card["key"] for card in cards}
    assert "warranty_expiring_30d" not in keys
    assert "overdue_returns" in keys
    assert "duplicate_assets" in keys


class ScopeAwareSession(FakeSession):
    """Answers department-subtree CTE queries itself; other statements pop the queue."""

    async def execute(self, stmt, *args, **kwargs):
        if "department_tree" in str(stmt):
            self.executed.append(stmt)
            return FakeResult(rows=[(1,), (2,)])
        return await super().execute(stmt, *args, **kwargs)


def test_all_advice_statements_compile_for_postgresql():
    from sqlalchemy.dialects import postgresql

    dialect = postgresql.dialect()

    class CompilingSession(FakeSession):
        async def execute(self, stmt, *args, **kwargs):
            stmt.compile(dialect=dialect)
            return await super().execute(stmt, *args, **kwargs)

    now = _now()
    db = CompilingSession(_all_results(now, now.date()))
    cards = asyncio.run(advisor.build_suggestions(db, _ctx(), limit=20))
    assert len(cards) == 10
    assert len(db.executed) == 11


def test_scoped_caller_gets_scope_condition_in_every_check():
    scoped = PermissionContext(
        user_id=9,
        is_superuser=False,
        roles=("dept_owner",),
        permissions=frozenset({"ai:use"}),
        unrestricted=False,
        department_ids=frozenset({1}),
    )
    now = _now()
    today = now.date()
    db = ScopeAwareSession(_all_results(now, today))
    cards = asyncio.run(advisor.build_suggestions(db, scoped, limit=20))
    assert cards, "受限数据范围的用户仍应得到建议"

    rendered = [str(stmt) for stmt in db.executed]
    assert any("department_tree" in text for text in rendered)
    # Every asset aggregate carries the scope predicate.
    asset_aggregates = [
        text for text in rendered
        if "FROM assets" in text and "department_tree" not in text and "count" in text.lower()
    ]
    assert asset_aggregates
    assert all("assets.department_id IN" in text for text in asset_aggregates), asset_aggregates
    # Scoped approval backlog only counts the caller's own pending applications.
    backlog_statements = [text for text in rendered if "approval_instances" in text]
    assert backlog_statements and "applicant_id" in backlog_statements[0]
