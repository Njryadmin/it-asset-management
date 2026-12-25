"""Stocktake scope resolution, item snapshot, state machine and statistics."""
from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from app.models.audit_log import AuditLog
from app.models.lifecycle import Stocktake, StocktakeItem
from app.models.models import AssetStatus
from app.schemas.lifecycle import (
    StocktakeCreate,
    StocktakeItemResponse,
    StocktakeItemUpdate,
    StocktakeResponse,
    StocktakeStats,
)
from app.services import stocktake_service as svc


class _FakeResult:
    def __init__(self, rows=(), scalar_one=None):
        self._rows = list(rows)
        self._scalar_one = scalar_one

    def all(self):
        return list(self._rows)

    def scalars(self):
        return self

    def scalar_one(self):
        return self._scalar_one

    def scalar_one_or_none(self):
        return self._rows[0] if self._rows else None


class _FakeDB:
    def __init__(self, *results, scalar=None):
        self._results = list(results)
        self.scalar_value = scalar
        self.added: list = []
        self.statements: list = []
        self.flushed = 0

    def add(self, obj) -> None:
        self.added.append(obj)

    def add_all(self, objs) -> None:
        self.added.extend(objs)

    async def flush(self) -> None:
        self.flushed += 1

    async def scalar(self, stmt):
        self.statements.append(stmt)
        return self.scalar_value

    async def execute(self, stmt, *args, **kwargs):
        self.statements.append(stmt)
        if self._results:
            return self._results.pop(0)
        return _FakeResult()

    @property
    def audits(self) -> list[AuditLog]:
        return [obj for obj in self.added if isinstance(obj, AuditLog)]

    @property
    def items(self) -> list[StocktakeItem]:
        return [obj for obj in self.added if isinstance(obj, StocktakeItem)]


class _Actor:
    def __init__(self, id: int = 8, full_name: str = "盘点员"):
        self.id = id
        self.full_name = full_name
        self.username = full_name.lower()


ACTOR = _Actor()


def _stocktake(status: str = "draft", **kwargs) -> Stocktake:
    return Stocktake(
        id=3,
        code="PD-202612-000001",
        name="2026 年 12 月盘点",
        scope_type="all",
        status=status,
        created_by=ACTOR.id,
        **kwargs,
    )


def _item(**kwargs) -> StocktakeItem:
    defaults = {
        "id": 11,
        "stocktake_id": 3,
        "asset_id": 1,
        "expected_status": "in_use",
        "expected_department_id": 10,
        "expected_user_id": 100,
        "result": "pending",
    }
    defaults.update(kwargs)
    return StocktakeItem(**defaults)


def _row(asset_id, status, department_id, assigned_to):
    return SimpleNamespace(
        id=asset_id, status=status, department_id=department_id, assigned_to=assigned_to
    )


# --------------------------------------------------------------------------- #
# Code + snapshot
# --------------------------------------------------------------------------- #
def test_stocktake_code_format():
    assert svc.stocktake_code("202612", 1) == "PD-202612-000001"
    assert svc.stocktake_code("202612", 42) == "PD-202612-000042"
    assert svc.stocktake_code("202701", 123456) == "PD-202701-123456"


def test_make_items_snapshots_expected_state():
    rows = [
        _row(1, AssetStatus.IN_USE, 10, 100),
        _row(2, "idle", None, None),
    ]
    items = svc.make_items(rows, stocktake_id=3)

    assert [item.asset_id for item in items] == [1, 2]
    assert [item.expected_status for item in items] == ["in_use", "idle"]
    assert items[0].expected_department_id == 10
    assert items[0].expected_user_id == 100
    assert items[1].expected_department_id is None
    assert all(item.result == "pending" for item in items)
    assert all(item.stocktake_id == 3 for item in items)
    assert all(item.actual_status is None for item in items)


# --------------------------------------------------------------------------- #
# Scope resolution
# --------------------------------------------------------------------------- #
async def test_scope_all_only_excludes_soft_deleted_assets():
    db = _FakeDB()
    conditions = await svc.scope_asset_conditions(db, "all", None)
    assert len(conditions) == 1
    assert db.statements == []  # nothing to expand


async def test_scope_department_expands_descendants():
    db = _FakeDB(_FakeResult([(10,), (11,), (12,)]))
    conditions = await svc.scope_asset_conditions(db, "department", 10)
    assert len(conditions) == 2
    clause = conditions[1]
    assert clause.left.name == "department_id"
    assert clause.right.value == [10, 11, 12]


async def test_scope_category_expands_subcategories():
    db = _FakeDB(_FakeResult([(5,), (6,)]))
    conditions = await svc.scope_asset_conditions(db, "category", 5)
    assert len(conditions) == 2
    clause = conditions[1]
    assert clause.left.name == "category_id"
    assert clause.right.value == [5, 6]


async def test_scope_requires_scope_id_for_department_and_category():
    for scope_type in ("department", "category"):
        db = _FakeDB()
        with pytest.raises(HTTPException) as excinfo:
            await svc.scope_asset_conditions(db, scope_type, None)
        assert excinfo.value.status_code == 400


async def test_scope_unknown_department_is_404():
    db = _FakeDB(_FakeResult([]))
    with pytest.raises(HTTPException) as excinfo:
        await svc.scope_asset_conditions(db, "department", 999)
    assert excinfo.value.status_code == 404


async def test_scope_unknown_category_is_404():
    db = _FakeDB(_FakeResult([]))
    with pytest.raises(HTTPException) as excinfo:
        await svc.scope_asset_conditions(db, "category", 999)
    assert excinfo.value.status_code == 404


async def test_invalid_scope_type_is_rejected():
    db = _FakeDB()
    with pytest.raises(HTTPException) as excinfo:
        await svc.scope_asset_conditions(db, "region", 1)
    assert excinfo.value.status_code == 400


# --------------------------------------------------------------------------- #
# Creation
# --------------------------------------------------------------------------- #
async def test_create_stocktake_generates_code_items_and_audit():
    db = _FakeDB(
        _FakeResult(scalar_one=1),  # sequence value
        _FakeResult([_row(1, AssetStatus.IN_USE, 10, 100), _row(2, AssetStatus.IDLE, None, None)]),
    )
    payload = StocktakeCreate(name="2026 年 12 月盘点", scopeType="all")
    stocktake, item_count = await svc.create_stocktake(db, payload=payload, actor=ACTOR)

    assert stocktake.status == "draft"
    assert stocktake.scope_type == "all"
    assert stocktake.scope_id is None
    assert stocktake.created_by == ACTOR.id
    assert stocktake.code.startswith("PD-")
    assert stocktake.code.endswith("-000001")
    assert item_count == 2

    items = db.items
    assert [item.asset_id for item in items] == [1, 2]
    assert items[0].expected_status == "in_use"

    audits = db.audits
    assert len(audits) == 1
    assert audits[0].biz_type == "stocktakes"
    assert audits[0].action == "CREATE"
    assert audits[0].after_state["item_count"] == 2


async def test_create_stocktake_with_no_assets_in_scope():
    db = _FakeDB(_FakeResult(scalar_one=2), _FakeResult([]))
    payload = StocktakeCreate(name="空盘点", scopeType="all")
    _stocktake_obj, item_count = await svc.create_stocktake(db, payload=payload, actor=ACTOR)
    assert item_count == 0
    assert db.items == []
    assert db.audits[0].after_state["item_count"] == 0


# --------------------------------------------------------------------------- #
# Statistics
# --------------------------------------------------------------------------- #
async def test_stats_by_stocktake_aggregates_results():
    db = _FakeDB(
        _FakeResult([(1, "match", 2), (1, "missing", 1), (1, "moved", 1), (1, "pending", 3)])
    )
    stats = await svc.stats_by_stocktake(db, [1, 2])
    assert stats[1] == {"total": 7, "pending": 3, "match": 2, "missing": 1, "moved": 1}
    assert stats[2] == {"total": 0, "pending": 0, "match": 0, "missing": 0, "moved": 0}


async def test_stats_by_stocktake_without_ids_does_not_query():
    db = _FakeDB()
    assert await svc.stats_by_stocktake(db, []) == {}
    assert db.statements == []


async def test_stocktake_stats_falls_back_to_empty():
    db = _FakeDB(_FakeResult([]))
    assert await svc.stocktake_stats(db, 9) == dict(svc.EMPTY_STATS)


# --------------------------------------------------------------------------- #
# State machine
# --------------------------------------------------------------------------- #
async def test_start_moves_draft_to_in_progress():
    db = _FakeDB()
    stocktake = _stocktake()
    await svc.start_stocktake(db, stocktake, ACTOR)
    assert stocktake.status == "in_progress"
    assert stocktake.started_at is not None
    assert [a.action for a in db.audits] == ["START"]


@pytest.mark.parametrize("status", ["in_progress", "completed", "cancelled"])
async def test_start_requires_draft(status):
    db = _FakeDB()
    stocktake = _stocktake(status=status)
    with pytest.raises(HTTPException) as excinfo:
        await svc.start_stocktake(db, stocktake, ACTOR)
    assert excinfo.value.status_code == 400
    assert stocktake.status == status


@pytest.mark.parametrize("status", ["draft", "in_progress"])
async def test_cancel_from_draft_or_in_progress(status):
    db = _FakeDB()
    stocktake = _stocktake(status=status)
    await svc.cancel_stocktake(db, stocktake, ACTOR)
    assert stocktake.status == "cancelled"
    audits = db.audits
    assert [a.action for a in audits] == ["CANCEL"]
    assert audits[0].before_state["status"] == status


@pytest.mark.parametrize("status", ["completed", "cancelled"])
async def test_cancel_requires_open_stocktake(status):
    db = _FakeDB()
    stocktake = _stocktake(status=status)
    with pytest.raises(HTTPException) as excinfo:
        await svc.cancel_stocktake(db, stocktake, ACTOR)
    assert excinfo.value.status_code == 400


@pytest.mark.parametrize("stocktake_status", ["draft", "in_progress"])
async def test_update_item_records_result_and_checker(stocktake_status):
    db = _FakeDB()
    stocktake = _stocktake(status=stocktake_status)
    item = _item()
    payload = StocktakeItemUpdate(
        result="moved", actualDepartmentId=12, actualUserId=101, note="已搬到 3 楼"
    )
    asset = SimpleNamespace(id=1, name="笔记本", asset_code="AST-1")

    await svc.update_item(db, stocktake=stocktake, item=item, payload=payload, actor=ACTOR, asset=asset)

    assert item.result == "moved"
    assert item.actual_department_id == 12
    assert item.actual_user_id == 101
    assert item.note == "已搬到 3 楼"
    assert item.checked_by == ACTOR.id
    assert item.checked_at is not None

    audits = db.audits
    assert len(audits) == 1
    assert audits[0].biz_type == "stocktakes"
    assert audits[0].action == "ITEM_CHECK"
    assert audits[0].before_state["result"] == "pending"
    assert audits[0].after_state["result"] == "moved"


async def test_update_item_clears_fields_sent_as_null():
    """显式传 null = 清空实盘字段；未传字段保持原值。"""
    db = _FakeDB()
    stocktake = _stocktake(status="in_progress")
    item = _item()
    item.actual_status = "in_use"
    item.actual_department_id = 12
    item.actual_user_id = 101
    item.note = "旧备注"

    payload = StocktakeItemUpdate(
        result="match", actualDepartmentId=None, actualUserId=None, note=None
    )
    await svc.update_item(db, stocktake=stocktake, item=item, payload=payload, actor=ACTOR)

    assert item.result == "match"
    assert item.actual_department_id is None
    assert item.actual_user_id is None
    assert item.note is None
    # 未在请求中出现的字段不会被清空
    assert item.actual_status == "in_use"


async def test_update_item_keeps_fields_that_were_not_sent():
    db = _FakeDB()
    stocktake = _stocktake(status="in_progress")
    item = _item()
    item.actual_department_id = 12
    item.note = "保留"

    payload = StocktakeItemUpdate(result="match")
    await svc.update_item(db, stocktake=stocktake, item=item, payload=payload, actor=ACTOR)

    assert item.actual_department_id == 12
    assert item.note == "保留"


@pytest.mark.parametrize("stocktake_status", ["completed", "cancelled"])
async def test_update_item_is_refused_when_stocktake_closed(stocktake_status):
    db = _FakeDB()
    stocktake = _stocktake(status=stocktake_status)
    item = _item()
    payload = StocktakeItemUpdate(result="match")
    with pytest.raises(HTTPException) as excinfo:
        await svc.update_item(db, stocktake=stocktake, item=item, payload=payload, actor=ACTOR)
    assert excinfo.value.status_code == 400
    assert item.result == "pending"
    assert db.audits == []


async def test_update_item_rejects_pending_as_a_result():
    db = _FakeDB()
    payload = SimpleNamespace(
        result="pending",
        actual_status=None,
        actual_department_id=None,
        actual_user_id=None,
        note=None,
    )
    with pytest.raises(HTTPException) as excinfo:
        await svc.update_item(db, stocktake=_stocktake(), item=_item(), payload=payload, actor=ACTOR)
    assert excinfo.value.status_code == 400


async def test_complete_requires_in_progress():
    db = _FakeDB()
    stocktake = _stocktake(status="draft")
    with pytest.raises(HTTPException) as excinfo:
        await svc.complete_stocktake(db, stocktake, ACTOR)
    assert excinfo.value.status_code == 400
    assert stocktake.status == "draft"


async def test_complete_stamps_checked_assets_and_returns_stats():
    db = _FakeDB(
        _FakeResult([(3, "match", 2), (3, "missing", 1), (3, "moved", 1), (3, "pending", 1)]),
        _FakeResult([1, 2, 3, 4]),
    )
    stocktake = _stocktake(status="in_progress")
    stats = await svc.complete_stocktake(db, stocktake, ACTOR)

    assert stats == {"total": 5, "pending": 1, "match": 2, "missing": 1, "moved": 1}
    assert stocktake.status == "completed"
    assert stocktake.completed_at is not None

    update_stmt = db.statements[-1]
    sql = str(update_stmt)
    assert sql.startswith("UPDATE assets")
    assert "last_stocktake_at" in sql
    assert update_stmt.compile().params["id_1"] == [1, 2, 3, 4]

    actions = [a.action for a in db.audits]
    assert actions == ["COMPLETE", "DIFF"]
    diff = db.audits[1]
    assert diff.biz_type == "stocktakes"
    assert diff.after_state == {"missing": 1, "moved": 1, "match": 2, "pending": 1}


async def test_complete_without_discrepancies_writes_no_diff_audit():
    db = _FakeDB(_FakeResult([(3, "match", 2), (3, "pending", 1)]), _FakeResult([1, 2]))
    stocktake = _stocktake(status="in_progress")
    stats = await svc.complete_stocktake(db, stocktake, ACTOR)

    assert stats == {"total": 3, "pending": 1, "match": 2, "missing": 0, "moved": 0}
    assert [a.action for a in db.audits] == ["COMPLETE"]


async def test_complete_skips_asset_update_when_nothing_was_checked():
    db = _FakeDB(_FakeResult([(3, "pending", 2)]), _FakeResult([]))
    stocktake = _stocktake(status="in_progress")
    await svc.complete_stocktake(db, stocktake, ACTOR)

    assert not [s for s in db.statements if str(s).startswith("UPDATE assets")]
    assert [a.action for a in db.audits] == ["COMPLETE"]


# --------------------------------------------------------------------------- #
# Schemas
# --------------------------------------------------------------------------- #
def test_stocktake_response_is_camel_case():
    stocktake = _stocktake(
        created_at=datetime(2026, 12, 25, 8, 0, tzinfo=timezone.utc),
    )
    payload = StocktakeResponse(
        id=stocktake.id,
        code=stocktake.code,
        name=stocktake.name,
        scope_type=stocktake.scope_type,
        scope_id=stocktake.scope_id,
        status=stocktake.status,
        item_count=2,
        created_at=stocktake.created_at,
        stats=StocktakeStats(total=2, pending=1, match=1),
    ).model_dump(by_alias=True)
    assert payload["scopeType"] == "all"
    assert payload["scopeId"] is None
    assert payload["itemCount"] == 2
    assert payload["stats"] == {
        "total": 2,
        "pending": 1,
        "match": 1,
        "missing": 0,
        "moved": 0,
    }
    assert "item_count" not in payload


def test_stocktake_item_response_is_camel_case():
    item = _item(checked_by=8, checked_at=datetime(2026, 12, 25, 9, 0, tzinfo=timezone.utc))
    payload = StocktakeItemResponse(
        id=item.id,
        stocktake_id=item.stocktake_id,
        asset_id=item.asset_id,
        asset_name="笔记本",
        asset_code="AST-1",
        expected_status=item.expected_status,
        expected_department_id=item.expected_department_id,
        expected_user_id=item.expected_user_id,
        result=item.result,
        checked_by=item.checked_by,
        checked_at=item.checked_at,
    ).model_dump(by_alias=True)
    assert payload["stocktakeId"] == 3
    assert payload["assetId"] == 1
    assert payload["expectedDepartmentId"] == 10
    assert payload["expectedUserId"] == 100
    assert payload["checkedBy"] == 8
    assert "asset_id" not in payload


def test_create_schema_accepts_camel_case_body():
    payload = StocktakeCreate.model_validate(
        {"name": "部门盘点", "scopeType": "department", "scopeId": 10, "note": "季度"}
    )
    assert payload.scope_type == "department"
    assert payload.scope_id == 10


def test_item_update_schema_only_allows_check_results():
    with pytest.raises(ValidationError):
        StocktakeItemUpdate.model_validate({"result": "pending"})
