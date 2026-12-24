"""Role catalogue, permission codes and rate-limit parsing."""
from __future__ import annotations

import pytest

from app.core.rbac import ALL_PERMISSIONS, PERMISSIONS, ROLE_DEFINITIONS, context_from_user
from app.core.rate_limit import parse_limit


def test_admin_role_holds_every_permission():
    assert set(ROLE_DEFINITIONS["admin"]["permissions"]) == set(ALL_PERMISSIONS)


def test_every_role_permission_is_a_known_code():
    for code, definition in ROLE_DEFINITIONS.items():
        unknown = set(definition["permissions"]) - set(PERMISSIONS)
        assert not unknown, f"角色 {code} 引用了未知权限：{sorted(unknown)}"


def test_roles_are_not_empty_and_codes_are_unique():
    codes = list(ROLE_DEFINITIONS)
    assert len(codes) == len(set(codes))
    for code, definition in ROLE_DEFINITIONS.items():
        assert definition["permissions"], f"角色 {code} 没有任何权限"
        assert definition["name"] and definition["description"]


def test_read_only_roles_cannot_mutate():
    mutating = {c for c in PERMISSIONS if c.endswith((":write", ":delete", ":act", ":approve", ":purchase", ":create", ":import", ":assign"))}
    for role in ("auditor", "viewer"):
        granted = set(ROLE_DEFINITIONS[role]["permissions"])
        assert not (granted & mutating), f"角色 {role} 不应包含写权限：{sorted(granted & mutating)}"


def test_context_from_user_without_roles_is_unprivileged():
    class _User:
        id = 5
        is_superuser = False
        role_assignments: list = []

    ctx = context_from_user(_User())
    assert ctx.permissions == frozenset()
    assert ctx.unrestricted is False
    assert ctx.department_ids == frozenset()
    assert ctx.has("assets:read") is False


def test_context_from_superuser_is_unrestricted():
    class _User:
        id = 1
        is_superuser = True
        role_assignments: list = []

    ctx = context_from_user(_User())
    assert ctx.has("anything:at-all")
    assert ctx.unrestricted is True


@pytest.mark.parametrize(
    "limit,expected",
    [
        ("5/minute", (5, 60)),
        ("20/minutes", (20, 60)),
        ("10/5m", (10, 300)),
        ("3/1h", (3, 3600)),
        ("100/day", (100, 86400)),
        ("2/30s", (2, 30)),
    ],
)
def test_parse_limit(limit, expected):
    assert parse_limit(limit) == expected


@pytest.mark.parametrize("limit", ["", "5", "5/fortnight", "x/minute"])
def test_parse_limit_rejects_garbage(limit):
    with pytest.raises(ValueError):
        parse_limit(limit)
