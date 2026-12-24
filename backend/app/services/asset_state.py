"""Asset lifecycle state machine (v3.1).

Single source of truth for which `AssetStatus` changes a manual action may make.
`scrapped` is a terminal state and is never reachable through this table: only a
completed disposal may scrap an asset, so a plain status edit, an import row or a
batch operation can never skip the disposal workflow.
"""
from __future__ import annotations

from fastapi import HTTPException, status

from app.models.models import AssetStatus

# Display / ordering order used by the transitions endpoint and error messages.
_STATUS_ORDER: tuple[AssetStatus, ...] = (
    AssetStatus.IDLE,
    AssetStatus.IN_USE,
    AssetStatus.MAINTENANCE,
    AssetStatus.RETIRED,
    AssetStatus.SCRAPPED,
)

ALLOWED_TRANSITIONS: dict[AssetStatus, frozenset[AssetStatus]] = {
    AssetStatus.IDLE: frozenset(
        {AssetStatus.IN_USE, AssetStatus.MAINTENANCE, AssetStatus.RETIRED}
    ),
    AssetStatus.IN_USE: frozenset(
        {AssetStatus.IDLE, AssetStatus.MAINTENANCE, AssetStatus.RETIRED}
    ),
    AssetStatus.MAINTENANCE: frozenset({AssetStatus.IDLE, AssetStatus.IN_USE}),
    AssetStatus.RETIRED: frozenset({AssetStatus.IDLE, AssetStatus.IN_USE}),
    AssetStatus.SCRAPPED: frozenset(),
}

STATUS_LABELS: dict[AssetStatus, str] = {
    AssetStatus.IN_USE: "使用中",
    AssetStatus.IDLE: "闲置",
    AssetStatus.MAINTENANCE: "维护中",
    AssetStatus.RETIRED: "已退役",
    AssetStatus.SCRAPPED: "已报废",
}

# Statuses a CSV import row may set; `scrapped` only comes from a disposal.
IMPORTABLE_STATUSES: frozenset[AssetStatus] = frozenset(
    {
        AssetStatus.IDLE,
        AssetStatus.IN_USE,
        AssetStatus.MAINTENANCE,
        AssetStatus.RETIRED,
    }
)


def coerce_status(value: AssetStatus | str) -> AssetStatus:
    if isinstance(value, AssetStatus):
        return value
    try:
        return AssetStatus(str(value))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=f"无效的资产状态：{value}") from exc


def allowed_targets(current: AssetStatus | str) -> list[AssetStatus]:
    """Statuses reachable from `current`, in a stable display order."""
    cur = coerce_status(current)
    allowed = ALLOWED_TRANSITIONS.get(cur, frozenset())
    return [item for item in _STATUS_ORDER if item in allowed]


def ensure_transition(current: AssetStatus | str, target: AssetStatus | str) -> None:
    """Raise 400 when `current -> target` is not an allowed transition."""
    cur = coerce_status(current)
    tgt = coerce_status(target)
    if tgt in ALLOWED_TRANSITIONS.get(cur, frozenset()):
        return
    allowed_text = "、".join(STATUS_LABELS[s] for s in allowed_targets(cur)) or "无"
    raise HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail=(
            f"当前状态 {STATUS_LABELS[cur]} 只能变更为 [{allowed_text}]，"
            f"不能变更为 {STATUS_LABELS[tgt]}"
        ),
    )


def transitions_payload() -> dict:
    """Shape returned by `GET /api/v1/asset-status/transitions`.

    Arrays of `{from, to}` / `{value, label}` instead of dicts keyed by status
    value: the frontend response interceptor rewrites every snake_case *key* to
    camelCase, and status values such as `in_use` are data, not field names.
    """
    return {
        "transitions": [
            {"from": s.value, "to": [t.value for t in allowed_targets(s)]} for s in _STATUS_ORDER
        ],
        "labels": [{"value": s.value, "label": STATUS_LABELS[s]} for s in _STATUS_ORDER],
    }


def parse_import_status(raw: str | None) -> AssetStatus:
    """Validate the status column of an import row.

    Blank means `idle`. `scrapped` is rejected: a scrapped asset needs a disposal
    record behind it. Raises `ValueError` with a Chinese message on bad input.
    """
    value = (raw or "").strip() or AssetStatus.IDLE.value
    try:
        parsed = AssetStatus(value)
    except ValueError:
        raise ValueError(f"状态「{value}」无效") from None
    if parsed not in IMPORTABLE_STATUSES:
        raise ValueError(f"状态「{value}」不允许通过导入设置（已报废资产只能由报废处置流程产生）")
    return parsed
