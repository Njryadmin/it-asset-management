"""Transfer (assign / transfer / revoke) effects and overdue helpers."""
from __future__ import annotations

from datetime import date, datetime, timezone
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.api.v1.endpoints.asset_transfers import (
    apply_transfer_to_asset,
    overdue_days,
    resolve_transfer_type,
)
from app.core.route_permissions import AUTHENTICATED, match
from app.models.models import AssetStatus

S = AssetStatus
NOW = datetime(2026, 12, 25, 8, 0, tzinfo=timezone.utc)


def _asset(status=S.IDLE, assigned_to=None, department_id=None):
    return SimpleNamespace(
        status=status,
        assigned_to=assigned_to,
        department_id=department_id,
        assigned_at=None,
        updated_at=None,
    )


# --------------------------------------------------------------------------- #
# assign (领用)
# --------------------------------------------------------------------------- #
def test_assign_moves_idle_asset_to_in_use():
    asset = _asset(status=S.IDLE, department_id=1)

    apply_transfer_to_asset(
        asset, transfer_type="assign", to_user_id=9, to_department_id=None, now=NOW
    )

    assert asset.status == S.IN_USE
    assert asset.assigned_to == 9
    assert asset.department_id == 1  # unchanged when no target department is sent
    assert asset.assigned_at == NOW
    assert asset.updated_at == NOW


def test_assign_can_also_move_the_department():
    asset = _asset(status=S.MAINTENANCE, department_id=1)

    apply_transfer_to_asset(
        asset, transfer_type="assign", to_user_id=9, to_department_id=4, now=NOW
    )

    assert asset.status == S.IN_USE
    assert asset.assigned_to == 9
    assert asset.department_id == 4
    assert asset.assigned_at == NOW


@pytest.mark.parametrize("status_value", [S.IN_USE, S.SCRAPPED])
def test_assign_from_in_use_or_scrapped_is_rejected(status_value):
    asset = _asset(status=status_value, assigned_to=3)

    with pytest.raises(HTTPException) as excinfo:
        apply_transfer_to_asset(
            asset, transfer_type="assign", to_user_id=9, to_department_id=None, now=NOW
        )

    assert excinfo.value.status_code == 400
    assert "只能变更为" in excinfo.value.detail
    # nothing was mutated before the check failed
    assert asset.status == status_value
    assert asset.assigned_to == 3
    assert asset.assigned_at is None


# --------------------------------------------------------------------------- #
# revoke (归还 / 收回)
# --------------------------------------------------------------------------- #
def test_revoke_clears_assignee_and_returns_to_idle():
    asset = _asset(status=S.IN_USE, assigned_to=9, department_id=2)

    apply_transfer_to_asset(
        asset, transfer_type="revoke", to_user_id=None, to_department_id=None, now=NOW
    )

    assert asset.status == S.IDLE
    assert asset.assigned_to is None
    assert asset.department_id == 2
    assert asset.updated_at == NOW


@pytest.mark.parametrize("status_value", [S.IDLE, S.SCRAPPED])
def test_revoke_from_idle_or_scrapped_is_rejected(status_value):
    asset = _asset(status=status_value, assigned_to=9)

    with pytest.raises(HTTPException) as excinfo:
        apply_transfer_to_asset(
            asset, transfer_type="revoke", to_user_id=None, to_department_id=None, now=NOW
        )

    assert excinfo.value.status_code == 400
    assert asset.status == status_value
    assert asset.assigned_to == 9


# --------------------------------------------------------------------------- #
# transfer (调拨)
# --------------------------------------------------------------------------- #
def test_transfer_keeps_status_and_updates_targets():
    asset = _asset(status=S.IN_USE, assigned_to=3, department_id=1)

    apply_transfer_to_asset(
        asset, transfer_type="transfer", to_user_id=9, to_department_id=4, now=NOW
    )

    assert asset.status == S.IN_USE
    assert asset.assigned_to == 9
    assert asset.department_id == 4
    assert asset.assigned_at is None  # a transfer is not a new 领用


def test_transfer_with_only_a_department_keeps_the_assignee():
    asset = _asset(status=S.IDLE, assigned_to=3, department_id=1)

    apply_transfer_to_asset(
        asset, transfer_type="transfer", to_user_id=None, to_department_id=4, now=NOW
    )

    assert asset.assigned_to == 3
    assert asset.department_id == 4
    assert asset.status == S.IDLE


def test_transfer_works_for_scrapped_assets_because_status_is_untouched():
    asset = _asset(status=S.SCRAPPED, assigned_to=None, department_id=1)

    apply_transfer_to_asset(
        asset, transfer_type="transfer", to_user_id=None, to_department_id=4, now=NOW
    )

    assert asset.department_id == 4
    assert asset.status == S.SCRAPPED


def test_unknown_transfer_type_is_422():
    asset = _asset(status=S.IDLE, assigned_to=3)

    with pytest.raises(HTTPException) as excinfo:
        apply_transfer_to_asset(
            asset, transfer_type="donate", to_user_id=9, to_department_id=None, now=NOW
        )

    assert excinfo.value.status_code == 422
    assert asset.assigned_to == 3


def test_omitted_transfer_type_defaults_to_plain_transfer():
    assert resolve_transfer_type(None) == "transfer"
    assert resolve_transfer_type("assign") == "assign"
    assert resolve_transfer_type("revoke") == "revoke"
    assert resolve_transfer_type("transfer") == "transfer"


# --------------------------------------------------------------------------- #
# overdue
# --------------------------------------------------------------------------- #
def test_overdue_days_counts_past_days_only():
    today = date(2026, 12, 25)
    assert overdue_days(date(2026, 12, 20), today) == 5
    assert overdue_days(date(2026, 12, 25), today) == 0
    assert overdue_days(date(2026, 12, 31), today) == 0


# --------------------------------------------------------------------------- #
# Route table: static paths must resolve to the intended requirement
# --------------------------------------------------------------------------- #
def test_new_routes_are_classified_in_the_route_table():
    assert match("GET", "/api/v1/asset-status/transitions") == AUTHENTICATED
    assert match("GET", "/api/v1/asset-transfers/overdue") == "transfers:read"
    assert match("GET", "/api/v1/asset-transfers/asset/42") == "transfers:read"
    assert match("GET", "/api/v1/purchase-requests/5/assets") == "purchases:read"
    assert match("GET", "/api/v1/purchase-requests/5") == "purchases:read"
    assert match("POST", "/api/v1/depreciation/snapshots") == "depreciation:write"
    assert match("GET", "/api/v1/depreciation/snapshots") == "depreciation:read"
    assert match("GET", "/api/v1/depreciation/snapshots/export") == "depreciation:read"
