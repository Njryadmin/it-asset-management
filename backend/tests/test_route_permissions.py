"""The authorisation table must stay in sync with the real routes."""
from __future__ import annotations

from fastapi.routing import APIRoute

from app.core.route_permissions import AUTHENTICATED, PUBLIC, RULES, is_declared, match


def test_static_paths_win_over_templated_ones():
    assert match("GET", "/api/v1/users/me/permissions") == AUTHENTICATED
    assert match("GET", "/api/v1/users/42") == "users:read"
    assert match("GET", "/api/v1/settings/public") == PUBLIC
    assert match("GET", "/api/v1/settings/static/logo_abc.png") == PUBLIC
    assert match("GET", "/api/v1/purchase-requests/pending") == "purchases:approve"
    assert match("GET", "/api/v1/purchase-requests/12") == "purchases:read"
    assert match("POST", "/api/v1/assets/import") == "assets:import"
    assert match("GET", "/api/v1/assets/9") == "assets:read"
    assert match("GET", "/api/v1/approval-instances/my-pending") == "approvals:act"
    assert match("GET", "/api/v1/approval-instances/3") == "approvals:read"


def test_unknown_routes_are_denied():
    assert match("GET", "/api/v1/does-not-exist") is None
    assert match("DELETE", "/api/v1/auth/login") is None  # method not granted
    assert match("POST", "/api/v1/users/1/roles") is None  # wrong method


def test_public_surface_is_minimal():
    public = {rule.template for rule in RULES if rule.requirement == PUBLIC}
    assert public == {
        "/api/v1/auth/login",
        "/api/v1/auth/register",
        "/api/v1/settings/public",
        "/api/v1/settings/static/{filename}",
    }


def test_every_route_is_classified():
    """A new endpoint without an entry must fail CI, not ship unauthenticated."""
    from app.main import app

    # FastAPI >= 0.11x keeps `include_router` results as `_IncludedRouter` objects,
    # so `app.routes` no longer exposes the flattened APIRoute list. Walking
    # `app.routes` therefore used to match *nothing* and passed vacuously; the
    # generated OpenAPI schema is the authoritative, fully-resolved route table.
    spec = app.openapi()
    paths: dict[str, dict] = spec.get("paths", {})

    # Guard against the check going vacuous again (e.g. a schema that silently
    # ends up empty would otherwise make this test pass without checking a thing).
    assert len(paths) > 50, f"路由表异常：只解析出 {len(paths)} 条路径，覆盖检查可能已失效"

    missing: list[str] = []
    for path, operations in paths.items():
        if not path.startswith("/api/v1"):
            continue
        for method in operations:
            if method.upper() in {"HEAD", "OPTIONS", "PARAMETERS"}:
                continue
            if not is_declared(method.upper(), path):
                missing.append(f"{method.upper()} {path}")

    assert not missing, "未登记权限的路由（默认拒绝，需在 route_permissions.py 登记）：\n" + "\n".join(
        sorted(missing)
    )


def test_no_declared_rule_points_at_a_missing_route():
    """The reverse direction: a permission entry for an endpoint that no longer exists."""
    from app.main import app

    spec = app.openapi()
    paths = {path for path in spec.get("paths", {}) if path.startswith("/api/v1")}
    declared = {
        (method, rule.template)
        for rule in RULES
        for method in rule.methods
        if rule.template.startswith("/api/v1")
    }

    stale = sorted(
        f"{method} {template}"
        for method, template in declared
        if template not in paths and not template.startswith("/api/v1/settings/static")
    )

    assert not stale, "权限表里存在已不存在的路由，请清理 route_permissions.py：\n" + "\n".join(stale)

