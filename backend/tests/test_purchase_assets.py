"""Purchase -> assets: one asset per requested unit (`purchase_service.mark_purchased`)."""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from decimal import Decimal
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.models.audit_log import AuditLog
from app.models.models import Asset, AssetStatus, PurchaseRequestStatus
from app.services import purchase_service


class _Result:
    def __init__(self, value):
        self._value = value

    def scalar_one(self):
        return self._value


class FakeSession:
    """The three calls mark_purchased makes: sequence upsert, add, flush."""

    def __init__(self):
        self.added: list = []
        self.sequence = 0
        self.flush_count = 0

    async def execute(self, statement, parameters=None):
        self.sequence += 1
        return _Result(self.sequence)

    def add(self, obj):
        self.added.append(obj)

    async def flush(self):
        self.flush_count += 1


def _pr(**overrides):
    data = {
        "id": 7,
        "title": "ThinkPad X1",
        "category_id": 3,
        "supplier_id": 5,
        "quantity": 3,
        "estimated_price": Decimal("5000.00"),
        "actual_price": None,
        "region": "上海",
        "status": PurchaseRequestStatus.APPROVED,
        "purchased_at": None,
    }
    data.update(overrides)
    return SimpleNamespace(**data)


def _actor():
    return SimpleNamespace(id=1, username="admin", full_name="管理员")


def _run(coro):
    return asyncio.run(coro)


def _audit_entries(db: FakeSession) -> list[AuditLog]:
    return [obj for obj in db.added if isinstance(obj, AuditLog)]


def test_creates_one_asset_per_unit_with_traceability():
    pr = _pr()
    db = FakeSession()

    assets = _run(purchase_service.mark_purchased(db, pr, _actor(), asset_code_prefix="AST"))

    assert len(assets) == 3
    assert all(isinstance(asset, Asset) for asset in assets)
    assert [asset.name for asset in assets] == ["ThinkPad X1", "ThinkPad X1 #2", "ThinkPad X1 #3"]
    assert [asset.purchase_request_id for asset in assets] == [7, 7, 7]
    assert all(asset.status == AssetStatus.IDLE for asset in assets)
    assert all(asset.category_id == 3 for asset in assets)
    assert all(asset.supplier_id == 5 for asset in assets)
    assert all(asset.region == "上海" for asset in assets)
    assert all(asset.purchase_price == Decimal("5000.00") for asset in assets)
    today = datetime.now(timezone.utc).date()
    assert all(asset.purchase_date == today for asset in assets)
    assert all(
        asset.description == "来源于采购申请单：ThinkPad X1（7）" for asset in assets
    )
    assert len({asset.asset_code for asset in assets}) == 3
    assert all(asset.asset_code.startswith("AST-") for asset in assets)

    assert pr.status == PurchaseRequestStatus.PURCHASED
    assert pr.purchased_at is not None


def test_single_unit_keeps_the_plain_title():
    pr = _pr(quantity=1)
    db = FakeSession()

    assets = _run(purchase_service.mark_purchased(db, pr, _actor()))

    assert [asset.name for asset in assets] == ["ThinkPad X1"]


def test_actual_price_override_is_written_back_and_used_for_every_asset():
    pr = _pr(quantity=2)
    db = FakeSession()

    assets = _run(
        purchase_service.mark_purchased(db, pr, _actor(), actual_price=Decimal("4800.00"))
    )

    assert pr.actual_price == Decimal("4800.00")
    assert all(asset.purchase_price == Decimal("4800.00") for asset in assets)


def test_existing_actual_price_wins_over_estimated_price():
    pr = _pr(quantity=2, actual_price=Decimal("4500.00"))
    db = FakeSession()

    assets = _run(purchase_service.mark_purchased(db, pr, _actor()))

    assert all(asset.purchase_price == Decimal("4500.00") for asset in assets)


def test_estimated_price_is_the_fallback():
    pr = _pr(quantity=1)
    db = FakeSession()

    assets = _run(purchase_service.mark_purchased(db, pr, _actor()))

    assert assets[0].purchase_price == Decimal("5000.00")


def test_each_asset_and_the_request_get_an_audit_entry():
    pr = _pr(quantity=3)
    db = FakeSession()

    _run(purchase_service.mark_purchased(db, pr, _actor()))

    entries = _audit_entries(db)
    asset_entries = [e for e in entries if e.biz_type == "assets" and e.action == "CREATE"]
    request_entries = [e for e in entries if e.biz_type == "purchase_requests"]
    assert len(asset_entries) == 3
    assert all((e.after_state or {}).get("purchase_request_id") == 7 for e in asset_entries)
    assert len(request_entries) == 1
    assert request_entries[0].action == "PURCHASE"
    assert request_entries[0].after_state["count"] == 3
    assert len(request_entries[0].after_state["asset_codes"]) == 3


def test_missing_category_is_rejected_before_any_write():
    pr = _pr(category_id=None)
    db = FakeSession()

    with pytest.raises(HTTPException) as excinfo:
        _run(purchase_service.mark_purchased(db, pr, _actor()))

    assert excinfo.value.status_code == 400
    assert excinfo.value.detail == "采购申请未指定分类，无法入库"
    assert db.added == []
    assert pr.status == PurchaseRequestStatus.APPROVED
    assert pr.purchased_at is None


@pytest.mark.parametrize(
    "status_value",
    [
        PurchaseRequestStatus.DRAFT,
        PurchaseRequestStatus.PENDING,
        PurchaseRequestStatus.REJECTED,
        PurchaseRequestStatus.PURCHASED,
    ],
)
def test_only_approved_requests_can_be_purchased(status_value):
    pr = _pr(status=status_value)
    db = FakeSession()

    with pytest.raises(HTTPException) as excinfo:
        _run(purchase_service.mark_purchased(db, pr, _actor()))

    assert excinfo.value.status_code == 400
    assert db.added == []
