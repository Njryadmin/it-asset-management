"""Asset lifecycle state machine (`app.services.asset_state`)."""
from __future__ import annotations

import pytest
from fastapi import HTTPException

from app.core.route_permissions import AUTHENTICATED, match
from app.models.models import AssetStatus
from app.services.asset_state import (
    ALLOWED_TRANSITIONS,
    IMPORTABLE_STATUSES,
    STATUS_LABELS,
    allowed_targets,
    ensure_transition,
    parse_import_status,
    transitions_payload,
)

S = AssetStatus


def test_transition_table_matches_contract():
    assert ALLOWED_TRANSITIONS == {
        S.IDLE: frozenset({S.IN_USE, S.MAINTENANCE, S.RETIRED}),
        S.IN_USE: frozenset({S.IDLE, S.MAINTENANCE, S.RETIRED}),
        S.MAINTENANCE: frozenset({S.IDLE, S.IN_USE}),
        S.RETIRED: frozenset({S.IDLE, S.IN_USE}),
        S.SCRAPPED: frozenset(),
    }


def test_every_status_is_covered_and_scrapped_is_terminal():
    assert set(ALLOWED_TRANSITIONS) == set(AssetStatus)
    assert ALLOWED_TRANSITIONS[S.SCRAPPED] == frozenset()
    for targets in ALLOWED_TRANSITIONS.values():
        assert S.SCRAPPED not in targets, "没有任何状态可以手动变更为 scrapped"


def test_labels_are_chinese():
    assert STATUS_LABELS == {
        S.IN_USE: "使用中",
        S.IDLE: "闲置",
        S.MAINTENANCE: "维护中",
        S.RETIRED: "已退役",
        S.SCRAPPED: "已报废",
    }


def test_allowed_targets_is_ordered_and_empty_for_terminal():
    assert allowed_targets(S.IDLE) == [S.IN_USE, S.MAINTENANCE, S.RETIRED]
    assert allowed_targets(S.MAINTENANCE) == [S.IDLE, S.IN_USE]
    assert allowed_targets(S.SCRAPPED) == []


@pytest.mark.parametrize(
    "current,target",
    [
        (S.IDLE, S.IN_USE),
        (S.IDLE, S.MAINTENANCE),
        (S.IDLE, S.RETIRED),
        (S.IN_USE, S.IDLE),
        (S.IN_USE, S.MAINTENANCE),
        (S.IN_USE, S.RETIRED),
        (S.MAINTENANCE, S.IDLE),
        (S.MAINTENANCE, S.IN_USE),
        (S.RETIRED, S.IDLE),
        (S.RETIRED, S.IN_USE),
    ],
)
def test_valid_transitions_pass(current, target):
    ensure_transition(current, target)


def test_string_values_are_accepted():
    ensure_transition("idle", "in_use")
    ensure_transition("in_use", "idle")


@pytest.mark.parametrize(
    "current,target",
    [
        (S.IDLE, S.IDLE),
        (S.IDLE, S.SCRAPPED),
        (S.IN_USE, S.IN_USE),
        (S.IN_USE, S.SCRAPPED),
        (S.MAINTENANCE, S.MAINTENANCE),
        (S.MAINTENANCE, S.RETIRED),
        (S.MAINTENANCE, S.SCRAPPED),
        (S.RETIRED, S.RETIRED),
        (S.RETIRED, S.MAINTENANCE),
        (S.RETIRED, S.SCRAPPED),
        (S.SCRAPPED, S.IDLE),
        (S.SCRAPPED, S.IN_USE),
        (S.SCRAPPED, S.SCRAPPED),
    ],
)
def test_illegal_transitions_raise_400_with_readable_detail(current, target):
    with pytest.raises(HTTPException) as excinfo:
        ensure_transition(current, target)
    assert excinfo.value.status_code == 400
    detail = excinfo.value.detail
    assert "只能变更为" in detail
    assert STATUS_LABELS[current] in detail
    assert STATUS_LABELS[target] in detail


def test_unknown_status_value_is_400():
    with pytest.raises(HTTPException) as excinfo:
        ensure_transition("idle", "lost")
    assert excinfo.value.status_code == 400


def test_transitions_payload_is_array_based():
    """Status values are data, not keys: the frontend rewrites snake_case dict keys."""
    payload = transitions_payload()

    assert isinstance(payload["transitions"], list)
    assert len(payload["transitions"]) == len(AssetStatus)
    assert {"from": "idle", "to": ["in_use", "maintenance", "retired"]} in payload["transitions"]
    assert {"from": "in_use", "to": ["idle", "maintenance", "retired"]} in payload["transitions"]
    assert {"from": "maintenance", "to": ["idle", "in_use"]} in payload["transitions"]
    assert {"from": "retired", "to": ["idle", "in_use"]} in payload["transitions"]
    assert {"from": "scrapped", "to": []} in payload["transitions"]

    assert isinstance(payload["labels"], list)
    assert len(payload["labels"]) == len(AssetStatus)
    assert {"value": "in_use", "label": "使用中"} in payload["labels"]
    assert {"value": "idle", "label": "闲置"} in payload["labels"]
    assert {"value": "maintenance", "label": "维护中"} in payload["labels"]
    assert {"value": "retired", "label": "已退役"} in payload["labels"]
    assert {"value": "scrapped", "label": "已报废"} in payload["labels"]

    for entry in payload["transitions"]:
        assert set(entry) == {"from", "to"}
    for entry in payload["labels"]:
        assert set(entry) == {"value", "label"}


def test_transitions_route_is_registered_as_authenticated():
    assert match("GET", "/api/v1/asset-status/transitions") == AUTHENTICATED


@pytest.mark.parametrize("raw", ["idle", "in_use", "maintenance", "retired", " idle ", "  in_use"])
def test_parse_import_status_accepts_the_four_importable_statuses(raw):
    parsed = parse_import_status(raw)
    assert parsed in IMPORTABLE_STATUSES
    assert parsed.value == raw.strip()


def test_parse_import_status_defaults_blank_to_idle():
    assert parse_import_status(None) == S.IDLE
    assert parse_import_status("") == S.IDLE
    assert parse_import_status("   ") == S.IDLE


def test_parse_import_status_rejects_scrapped():
    with pytest.raises(ValueError) as excinfo:
        parse_import_status("scrapped")
    assert "不允许" in str(excinfo.value)


def test_parse_import_status_rejects_unknown_value():
    with pytest.raises(ValueError) as excinfo:
        parse_import_status("broken")
    assert "无效" in str(excinfo.value)
