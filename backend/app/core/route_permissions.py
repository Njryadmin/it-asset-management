"""Central authorisation table.

Every API route must appear here. The check runs as a router-level dependency,
so a new endpoint that is not listed is **denied by default** and the coverage
test (`tests/test_route_permissions.py`) fails CI until it is classified.

Requirement values:
    PUBLIC          no authentication required
    AUTHENTICATED   any active user
    "<code>"        a permission code from app.core.rbac.PERMISSIONS
"""
from __future__ import annotations

import re
from dataclasses import dataclass

PUBLIC = "public"
AUTHENTICATED = "authenticated"

_PARAM_RE = re.compile(r"\{[^}]+\}")


@dataclass(frozen=True)
class Rule:
    methods: frozenset[str]
    template: str
    requirement: str
    regex: re.Pattern[str]

    @property
    def specificity(self) -> tuple[int, int]:
        return (len(_PARAM_RE.findall(self.template)), -len(self.template))


def _compile(template: str) -> re.Pattern[str]:
    pattern = "^" + _PARAM_RE.sub(r"[^/]+", re.escape(template).replace(r"\{", "{").replace(r"\}", "}")) + "$"
    return re.compile(pattern)


def _rule(methods: str, template: str, requirement: str) -> Rule:
    return Rule(
        methods=frozenset(m.strip().upper() for m in methods.split(",")),
        template=template,
        requirement=requirement,
        regex=_compile(template),
    )


_P = "/api/v1"

# fmt: off
RULES: tuple[Rule, ...] = tuple(
    _rule(methods, path, requirement)
    for methods, path, requirement in [
        # ---------- auth ----------
        ("POST", f"{_P}/auth/login", PUBLIC),
        ("POST", f"{_P}/auth/register", PUBLIC),
        ("GET", f"{_P}/auth/me", AUTHENTICATED),
        ("POST", f"{_P}/auth/logout", AUTHENTICATED),
        ("POST", f"{_P}/auth/change-password", AUTHENTICATED),

        # ---------- users & roles ----------
        ("GET", f"{_P}/users/me/permissions", AUTHENTICATED),
        ("GET", f"{_P}/users", "users:read"),
        ("POST", f"{_P}/users", "users:write"),
        ("GET", f"{_P}/users/{{user_id}}", "users:read"),
        ("PUT", f"{_P}/users/{{user_id}}", "users:write"),
        ("DELETE", f"{_P}/users/{{user_id}}", "users:write"),
        ("POST", f"{_P}/users/{{user_id}}/toggle-status", "users:write"),
        ("PUT", f"{_P}/users/{{user_id}}/password", AUTHENTICATED),
        ("POST", f"{_P}/users/{{user_id}}/reset-password", "users:write"),
        ("GET", f"{_P}/users/{{user_id}}/roles", "users:read"),
        ("PUT", f"{_P}/users/{{user_id}}/roles", "users:write"),
        ("GET", f"{_P}/roles", "roles:read"),
        ("GET", f"{_P}/roles/permissions", "roles:read"),

        # ---------- categories ----------
        ("GET", f"{_P}/categories", "categories:read"),
        ("GET", f"{_P}/categories/tree", "categories:read"),
        ("GET", f"{_P}/categories/export", "categories:read"),
        ("GET", f"{_P}/categories/template", "categories:read"),
        ("POST", f"{_P}/categories/import", "categories:write"),
        ("GET", f"{_P}/categories/{{category_id}}", "categories:read"),
        ("POST", f"{_P}/categories", "categories:write"),
        ("PUT", f"{_P}/categories/{{category_id}}", "categories:write"),
        ("DELETE", f"{_P}/categories/{{category_id}}", "categories:write"),

        # ---------- suppliers ----------
        ("GET", f"{_P}/suppliers", "suppliers:read"),
        ("GET", f"{_P}/suppliers/export", "suppliers:read"),
        ("GET", f"{_P}/suppliers/template", "suppliers:read"),
        ("POST", f"{_P}/suppliers/import", "suppliers:write"),
        ("POST", f"{_P}/suppliers/{{supplier_id}}/toggle-status", "suppliers:write"),
        ("GET", f"{_P}/suppliers/{{supplier_id}}", "suppliers:read"),
        ("POST", f"{_P}/suppliers", "suppliers:write"),
        ("PUT", f"{_P}/suppliers/{{supplier_id}}", "suppliers:write"),
        ("DELETE", f"{_P}/suppliers/{{supplier_id}}", "suppliers:write"),

        # ---------- departments ----------
        ("GET", f"{_P}/departments", "departments:read"),
        ("GET", f"{_P}/departments/tree", "departments:read"),
        ("GET", f"{_P}/departments/export", "departments:read"),
        ("GET", f"{_P}/departments/template", "departments:read"),
        ("POST", f"{_P}/departments/import", "departments:write"),
        ("GET", f"{_P}/departments/{{department_id}}", "departments:read"),
        ("POST", f"{_P}/departments", "departments:write"),
        ("PUT", f"{_P}/departments/{{department_id}}", "departments:write"),
        ("DELETE", f"{_P}/departments/{{department_id}}", "departments:write"),

        # ---------- assets ----------
        ("GET", f"{_P}/assets", "assets:read"),
        ("GET", f"{_P}/assets/stats", "assets:read"),
        ("GET", f"{_P}/assets/template", "assets:read"),
        ("GET", f"{_P}/assets/export", "assets:export"),
        ("POST", f"{_P}/assets/import", "assets:import"),
        ("POST", f"{_P}/assets/batch-delete", "assets:delete"),
        ("POST", f"{_P}/assets/batch-transfer", "assets:assign"),
        ("GET", f"{_P}/assets/{{asset_id}}", "assets:read"),
        ("POST", f"{_P}/assets", "assets:write"),
        ("PUT", f"{_P}/assets/{{asset_id}}", "assets:write"),
        ("DELETE", f"{_P}/assets/{{asset_id}}", "assets:delete"),

        # ---------- purchase requests ----------
        ("GET", f"{_P}/purchase-requests", "purchases:read"),
        ("GET", f"{_P}/purchase-requests/pending", "purchases:approve"),
        ("GET", f"{_P}/purchase-requests/{{request_id}}", "purchases:read"),
        ("POST", f"{_P}/purchase-requests", "purchases:create"),
        ("PUT", f"{_P}/purchase-requests/{{request_id}}", "purchases:create"),
        ("DELETE", f"{_P}/purchase-requests/{{request_id}}", "purchases:create"),
        ("POST", f"{_P}/purchase-requests/{{request_id}}/submit", "purchases:create"),
        ("POST", f"{_P}/purchase-requests/{{request_id}}/purchase", "purchases:purchase"),

        # ---------- approval flows ----------
        ("GET", f"{_P}/approval-flows", "approvals:config"),
        ("POST", f"{_P}/approval-flows", "approvals:config"),
        ("GET", f"{_P}/approval-flows/{{flow_id}}", "approvals:config"),
        ("PUT", f"{_P}/approval-flows/{{flow_id}}", "approvals:config"),
        ("DELETE", f"{_P}/approval-flows/{{flow_id}}", "approvals:config"),

        # ---------- approval instances ----------
        ("GET", f"{_P}/approval-instances", "approvals:read"),
        ("GET", f"{_P}/approval-instances/my-pending", "approvals:act"),
        ("GET", f"{_P}/approval-instances/my-applications", AUTHENTICATED),
        ("GET", f"{_P}/approval-instances/my-history", "approvals:read"),
        ("GET", f"{_P}/approval-instances/{{instance_id}}", "approvals:read"),
        ("POST", f"{_P}/approval-instances/{{instance_id}}/approve", "approvals:act"),
        ("POST", f"{_P}/approval-instances/{{instance_id}}/reject", "approvals:act"),

        # ---------- dashboard & reports ----------
        ("GET", f"{_P}/dashboard/stats", "assets:read"),
        ("GET", f"{_P}/reports/assets/summary", "reports:read"),
        ("GET", f"{_P}/reports/assets/distribution", "reports:read"),
        ("GET", f"{_P}/reports/assets/trend", "reports:read"),
        ("GET", f"{_P}/reports/purchases/summary", "reports:read"),

        # ---------- reminders ----------
        ("GET", f"{_P}/reminders/warranty-expiring", "maintenance:read"),
        ("GET", f"{_P}/reminders/maintenance-due", "maintenance:read"),
        ("GET", f"{_P}/reminders/summary", "maintenance:read"),

        # ---------- maintenance logs ----------
        ("GET", f"{_P}/asset-maintenance-logs", "maintenance:read"),
        ("POST", f"{_P}/asset-maintenance-logs", "maintenance:write"),
        ("PUT", f"{_P}/asset-maintenance-logs/{{log_id}}", "maintenance:write"),
        ("DELETE", f"{_P}/asset-maintenance-logs/{{log_id}}", "maintenance:write"),

        # ---------- transfers ----------
        ("POST", f"{_P}/asset-transfers", "transfers:write"),
        ("GET", f"{_P}/asset-transfers", "transfers:read"),
        ("GET", f"{_P}/asset-transfers/asset/{{asset_id}}", "transfers:read"),

        # ---------- depreciation ----------
        ("GET", f"{_P}/depreciation/list", "depreciation:read"),
        ("GET", f"{_P}/depreciation/asset/{{asset_id}}", "depreciation:read"),

        # ---------- audit logs ----------
        ("GET", f"{_P}/audit-logs", "audit:read"),
        ("GET", f"{_P}/audit-logs/{{audit_log_id}}", "audit:read"),

        # ---------- settings ----------
        ("GET", f"{_P}/settings/public", PUBLIC),
        ("GET", f"{_P}/settings/static/{{filename}}", PUBLIC),
        ("GET", f"{_P}/settings", "settings:read"),
        ("PUT", f"{_P}/settings", "settings:write"),
        ("GET", f"{_P}/settings/themes", AUTHENTICATED),
        ("GET", f"{_P}/settings/theme", AUTHENTICATED),
        ("GET", f"{_P}/settings/asset-codes", "assets:read"),
        ("GET", f"{_P}/settings/profile", AUTHENTICATED),
        ("PUT", f"{_P}/settings/profile", AUTHENTICATED),
        ("PUT", f"{_P}/settings/password", AUTHENTICATED),
        ("POST", f"{_P}/settings/upload-logo", "settings:write"),
        ("POST", f"{_P}/settings/upload-favicon", "settings:write"),

        # ---------- asset status machine ----------
        ("GET", f"{_P}/asset-status/transitions", AUTHENTICATED),

        # ---------- asset attachments ----------
        ("GET", f"{_P}/assets/{{asset_id}}/attachments", "attachments:read"),
        ("POST", f"{_P}/assets/{{asset_id}}/attachments", "attachments:write"),
        ("GET", f"{_P}/attachments/{{attachment_id}}/download", "attachments:read"),
        ("DELETE", f"{_P}/attachments/{{attachment_id}}", "attachments:write"),

        # ---------- purchase -> assets ----------
        ("GET", f"{_P}/purchase-requests/{{request_id}}/assets", "purchases:read"),

        # ---------- disposals ----------
        ("GET", f"{_P}/disposals", "disposals:read"),
        ("POST", f"{_P}/disposals", "disposals:write"),
        ("GET", f"{_P}/disposals/{{disposal_id}}", "disposals:read"),
        ("POST", f"{_P}/disposals/{{disposal_id}}/approve", "disposals:approve"),
        ("POST", f"{_P}/disposals/{{disposal_id}}/reject", "disposals:approve"),
        ("POST", f"{_P}/disposals/{{disposal_id}}/complete", "disposals:write"),

        # ---------- stocktakes ----------
        ("GET", f"{_P}/stocktakes", "stocktakes:read"),
        ("POST", f"{_P}/stocktakes", "stocktakes:write"),
        ("GET", f"{_P}/stocktakes/{{stocktake_id}}", "stocktakes:read"),
        ("GET", f"{_P}/stocktakes/{{stocktake_id}}/items", "stocktakes:read"),
        ("PUT", f"{_P}/stocktakes/{{stocktake_id}}/items/{{item_id}}", "stocktakes:write"),
        ("POST", f"{_P}/stocktakes/{{stocktake_id}}/start", "stocktakes:write"),
        ("POST", f"{_P}/stocktakes/{{stocktake_id}}/complete", "stocktakes:write"),
        ("POST", f"{_P}/stocktakes/{{stocktake_id}}/cancel", "stocktakes:write"),

        # ---------- transfers (overdue returns) ----------
        ("GET", f"{_P}/asset-transfers/overdue", "transfers:read"),

        # ---------- depreciation snapshots ----------
        ("POST", f"{_P}/depreciation/snapshots", "depreciation:write"),
        ("GET", f"{_P}/depreciation/snapshots", "depreciation:read"),
        ("GET", f"{_P}/depreciation/snapshots/export", "depreciation:read"),

        # ---------- reminder centre & global search ----------
        ("GET", f"{_P}/reminders/center", AUTHENTICATED),
        ("GET", f"{_P}/search", AUTHENTICATED),

        # ---------- notifications ----------
        ("GET", f"{_P}/notifications/settings", "notifications:read"),
        ("PUT", f"{_P}/notifications/settings", "notifications:write"),
        ("POST", f"{_P}/notifications/test", "notifications:write"),
        ("GET", f"{_P}/notifications/outbox", "notifications:read"),
        ("POST", f"{_P}/notifications/digest", "notifications:write"),
        ("GET", f"{_P}/notifications/templates", "notifications:read"),

        # ---------- AI assistant ----------
        ("POST", f"{_P}/ai/ask", "ai:use"),
        ("GET", f"{_P}/ai/suggestions", "ai:use"),
        ("GET", f"{_P}/ai/examples", "ai:use"),
        ("POST", f"{_P}/ai/import/analyze", "assets:import"),
        ("POST", f"{_P}/ai/import/remap", "assets:import"),
        ("POST", f"{_P}/ai/import/commit", "assets:import"),
        ("POST", f"{_P}/ai/export/plan", "assets:export"),
        ("GET", f"{_P}/ai/config", "settings:read"),
        ("PUT", f"{_P}/ai/config", "settings:write"),
    ]
)
# fmt: on

# Static paths must win over templated ones (e.g. /users/me/permissions vs /users/{id}).
_SORTED_RULES: tuple[Rule, ...] = tuple(sorted(RULES, key=lambda r: r.specificity))

_DECLARED: frozenset[tuple[str, str]] = frozenset(
    (method, rule.template) for rule in RULES for method in rule.methods
)


def match(method: str, path: str) -> str | None:
    """Return the requirement for a concrete request, or None when unclassified."""
    method = method.upper()
    for rule in _SORTED_RULES:
        if method in rule.methods and rule.regex.match(path):
            return rule.requirement
    return None


def is_declared(method: str, path_template: str) -> bool:
    """Used by the coverage test: is this FastAPI route template classified?"""
    return (method.upper(), path_template) in _DECLARED
