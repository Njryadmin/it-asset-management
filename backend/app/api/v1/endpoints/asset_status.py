"""Asset status transition catalogue.

The frontend renders the allowed next statuses from here instead of duplicating
the state machine; the transition rules themselves live in
`app.services.asset_state`. Authorisation is the router-level table entry
(`GET /api/v1/asset-status/transitions` -> AUTHENTICATED).
"""
from __future__ import annotations

from fastapi import APIRouter, Depends

from app.core.auth import get_current_active_user
from app.models.models import User
from app.services.asset_state import transitions_payload

router = APIRouter(prefix="/asset-status", tags=["资产管理"])


@router.get("/transitions")
async def get_status_transitions(
    _user: User = Depends(get_current_active_user),
) -> dict:
    """返回各状态的允许流转与中文标签（任意已登录用户可读）。"""
    return transitions_payload()
