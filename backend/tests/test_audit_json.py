"""Audit payloads must survive JSON encoding (Decimal, dates, enums)."""
from __future__ import annotations

import json
from datetime import date, datetime, timezone
from decimal import Decimal
from uuid import UUID

from app.models.models import AssetStatus
from app.services.audit_service import jsonable, snapshot


def test_decimal_money_is_encodable():
    assert jsonable(Decimal("5000.00")) == 5000.0
    assert jsonable(Decimal("0.05")) == 0.05


def test_dates_and_enums():
    assert jsonable(date(2026, 1, 15)) == "2026-01-15"
    assert jsonable(datetime(2026, 1, 15, 8, 30, tzinfo=timezone.utc)) == "2026-01-15T08:30:00+00:00"
    assert jsonable(AssetStatus.IN_USE) == "in_use"
    assert jsonable(UUID("12345678-1234-5678-1234-567812345678")) == (
        "12345678-1234-5678-1234-567812345678"
    )


def test_nested_payload_round_trips_through_json():
    payload = {
        "purchase_price": Decimal("1200.50"),
        "warranty_expire_date": date(2027, 1, 15),
        "status": AssetStatus.IDLE,
        "tags": {"a", "b"},
        "rows": [{"cost": Decimal("3.20")}, None, 7],
        "blob": b"ok",
    }
    encoded = json.dumps(jsonable(payload))
    decoded = json.loads(encoded)
    assert decoded["purchase_price"] == 1200.5
    assert decoded["warranty_expire_date"] == "2027-01-15"
    assert decoded["status"] == "idle"
    assert sorted(decoded["tags"]) == ["a", "b"]
    assert decoded["rows"][0]["cost"] == 3.2
    assert decoded["blob"] == "ok"


def test_snapshot_uses_jsonable_conversion():
    class _Asset:
        purchase_price = Decimal("999.99")
        warranty_expire_date = date(2026, 12, 31)
        status = AssetStatus.MAINTENANCE
        name = "笔记本"
        missing = None

    snap = snapshot(_Asset(), ["purchase_price", "warranty_expire_date", "status", "name"])
    assert snap == {
        "purchase_price": 999.99,
        "warranty_expire_date": "2026-12-31",
        "status": "maintenance",
        "name": "笔记本",
    }
    json.dumps(snap)  # must not raise
