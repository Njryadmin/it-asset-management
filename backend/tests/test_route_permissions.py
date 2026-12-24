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

    missing: list[str] = []
    for route in app.routes:
        if not isinstance(route, APIRoute):
            continue
        if not route.path.startswith("/api/v1"):
            continue
        for method in route.methods or set():
            if method in {"HEAD", "OPTIONS"}:
                continue
            if not is_declared(method, route.path):
                missing.append(f"{method} {route.path}")

    assert not missing, "未登记权限的路由（默认拒绝，需在 route_permissions.py 登记）：\n" + "\n".join(
        sorted(missing)
    )
