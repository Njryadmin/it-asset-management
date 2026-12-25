"""Disposal state machine: transitions, self-approval guard and audit trail."""
from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal

import pytest
from fastapi import HTTPException

from app.models.audit_log import AuditLog
from app.models.lifecycle import AssetDisposal
from app.models.models import Asset, AssetStatus
from app.schemas.lifecycle import (
    DisposalCompleteRequest,
    DisposalCreate,
    DisposalResponse,
)
from app.services import disposal_service as svc


class _FakeResult:
    def __init__(self, rows):
        self._rows = list(rows)

    def all(self):
        return list(self._rows)

    def scalars(self):
        return self

    def scalar_one_or_none(self):
        return self._rows[0] if self._rows else None


class _FakeDB:
    def __init__(self, *, scalar=None, rows=None):
        self.scalar_value = scalar
        self.rows = list(rows or [])
        self.added: list = []
        self.flushed = 0
        self.statements: list = []

    def add(self, obj) -> None:
        self.added.append(obj)

    async def flush(self) -> None:
        self.flushed += 1

    async def scalar(self, stmt):
        self.statements.append(stmt)
        return self.scalar_value

    async def execute(self, stmt, *args, **kwargs):
        self.statements.append(stmt)
        return _FakeResult(self.rows)

    @property
    def audits(self) -> list[AuditLog]:
        return [obj for obj in self.added if isinstance(obj, AuditLog)]


class _Actor:
    def __init__(self, id: int, full_name: str):
        self.id = id
        self.full_name = full_name
        self.username = full_name.lower()


def _asset(status=AssetStatus.IN_USE, **kwargs) -> Asset:
    return Asset(
        id=1,
        name="笔记本",
        asset_code="AST-202612-000001",
        category_id=1,
        status=status,
        **kwargs,
    )


def _disposal(status: str = "pending", requested_by: int = 7, **kwargs) -> AssetDisposal:
    return AssetDisposal(
        id=1,
        asset_id=1,
        status=status,
        reason="电池鼓包无法修复",
        requested_by=requested_by,
        **kwargs,
    )


REQUESTER = _Actor(7, "申请人")
APPROVER = _Actor(8, "审批人")


# --------------------------------------------------------------------------- #
# Create
# --------------------------------------------------------------------------- #
async def test_create_disposal_is_pending_and_audited():
    db = _FakeDB(scalar=0)
    payload = DisposalCreate(assetId=1, reason="电池鼓包", method="recycle", residualValue="100.50")
    disposal = await svc.create_disposal(db, asset=_asset(), payload=payload, actor=REQUESTER)

    assert disposal.status == "pending"
    assert disposal.requested_by == REQUESTER.id
    assert disposal.asset_id == 1
    assert disposal.method == "recycle"
    assert disposal.residual_value == Decimal("100.50")
    assert disposal.approved_by is None

    audits = db.audits
    assert len(audits) == 1
    assert audits[0].biz_type == "asset_disposals"
    assert audits[0].action == "CREATE"
    assert audits[0].asset_code == "AST-202612-000001"


async def test_create_disposal_refuses_scrapped_asset():
    db = _FakeDB(scalar=0)
    payload = DisposalCreate(assetId=1, reason="再次申请")
    with pytest.raises(HTTPException) as excinfo:
        await svc.create_disposal(
            db, asset=_asset(status=AssetStatus.SCRAPPED), payload=payload, actor=REQUESTER
        )
    assert excinfo.value.status_code == 400
    assert db.audits == []


async def test_create_disposal_refuses_soft_deleted_asset():
    db = _FakeDB(scalar=0)
    payload = DisposalCreate(assetId=1, reason="x")
    with pytest.raises(HTTPException) as excinfo:
        await svc.create_disposal(
            db,
            asset=_asset(deleted_at=datetime(2026, 12, 1, tzinfo=timezone.utc)),
            payload=payload,
            actor=REQUESTER,
        )
    assert excinfo.value.status_code == 404


async def test_create_disposal_refuses_second_open_request():
    db = _FakeDB(scalar=1)  # an existing pending/approved disposal
    payload = DisposalCreate(assetId=1, reason="重复申请")
    with pytest.raises(HTTPException) as excinfo:
        await svc.create_disposal(db, asset=_asset(), payload=payload, actor=REQUESTER)
    assert excinfo.value.status_code == 400
    assert db.audits == []


# --------------------------------------------------------------------------- #
# Approve / reject
# --------------------------------------------------------------------------- #
async def test_approve_moves_pending_to_approved():
    db = _FakeDB()
    disposal = _disposal()
    await svc.approve_disposal(db, disposal, APPROVER, asset=_asset(), comment="同意报废")

    assert disposal.status == "approved"
    assert disposal.approved_by == APPROVER.id
    assert disposal.approved_at is not None
    assert disposal.approver_comment == "同意报废"
    audits = db.audits
    assert [a.action for a in audits] == ["APPROVE"]
    assert audits[0].biz_type == "asset_disposals"
    assert audits[0].before_state["status"] == "pending"
    assert audits[0].after_state["status"] == "approved"


async def test_requester_cannot_approve_own_request():
    db = _FakeDB()
    disposal = _disposal(requested_by=REQUESTER.id)
    with pytest.raises(HTTPException) as excinfo:
        await svc.approve_disposal(db, disposal, REQUESTER, asset=_asset())
    # 自审拦截与采购审批保持一致：403（权限语义），而非 400（参数语义）
    assert excinfo.value.status_code == 403
    assert disposal.status == "pending"
    assert db.audits == []


@pytest.mark.parametrize("status", ["approved", "rejected", "completed"])
async def test_approve_requires_pending(status):
    db = _FakeDB()
    disposal = _disposal(status=status)
    with pytest.raises(HTTPException) as excinfo:
        await svc.approve_disposal(db, disposal, APPROVER, asset=_asset())
    assert excinfo.value.status_code == 400


async def test_reject_moves_pending_to_rejected():
    db = _FakeDB()
    disposal = _disposal()
    await svc.reject_disposal(db, disposal, APPROVER, comment="资产仍可使用", asset=_asset())

    assert disposal.status == "rejected"
    assert disposal.approver_comment == "资产仍可使用"
    assert disposal.approved_by == APPROVER.id
    audits = db.audits
    assert [a.action for a in audits] == ["REJECT"]
    assert audits[0].after_state["status"] == "rejected"


async def test_reject_requires_a_reason():
    db = _FakeDB()
    with pytest.raises(HTTPException) as excinfo:
        await svc.reject_disposal(db, _disposal(), APPROVER, comment="  ", asset=_asset())
    assert excinfo.value.status_code == 400


async def test_reject_requires_pending():
    db = _FakeDB()
    with pytest.raises(HTTPException) as excinfo:
        await svc.reject_disposal(db, _disposal(status="approved"), APPROVER, comment="不", asset=_asset())
    assert excinfo.value.status_code == 400


# --------------------------------------------------------------------------- #
# Complete
# --------------------------------------------------------------------------- #
async def test_complete_scraps_the_asset_and_writes_two_audits():
    db = _FakeDB()
    asset = _asset()
    disposal = _disposal(status="approved", approved_by=APPROVER.id)
    payload = DisposalCompleteRequest(method="sale", residualValue="88.00", note="已出售")
    disposed_at = datetime(2026, 12, 20, 9, 30, tzinfo=timezone.utc)

    await svc.complete_disposal(
        db,
        disposal,
        asset,
        APPROVER,
        method=payload.method,
        residual_value=payload.residual_value,
        disposed_at=disposed_at,
        note=payload.note,
    )

    assert disposal.status == "completed"
    assert disposal.disposed_at == disposed_at
    assert disposal.method == "sale"
    assert disposal.residual_value == Decimal("88.00")
    assert disposal.note == "已出售"

    assert asset.status == AssetStatus.SCRAPPED
    assert asset.scrapped_at == disposed_at

    audits = db.audits
    assert [(a.biz_type, a.action) for a in audits] == [
        ("asset_disposals", "COMPLETE"),
        ("assets", "SCRAP"),
    ]
    assert audits[0].biz_id == disposal.id
    assert audits[1].biz_id == asset.id
    assert audits[1].asset_code == asset.asset_code
    assert audits[1].before_state["status"] == "in_use"
    assert audits[1].after_state["status"] == "scrapped"
    assert audits[1].after_state["disposal_id"] == disposal.id


async def test_complete_defaults_disposed_at_to_now():
    db = _FakeDB()
    asset = _asset()
    disposal = _disposal(status="approved")
    before = datetime.now(timezone.utc)
    await svc.complete_disposal(db, disposal, asset, APPROVER, method="destruction")
    assert disposal.disposed_at is not None
    assert disposal.disposed_at >= before
    assert asset.scrapped_at == disposal.disposed_at


@pytest.mark.parametrize("status", ["pending", "rejected", "completed"])
async def test_complete_requires_approved(status):
    db = _FakeDB()
    asset = _asset()
    with pytest.raises(HTTPException) as excinfo:
        await svc.complete_disposal(db, _disposal(status=status), asset, APPROVER, method="sale")
    assert excinfo.value.status_code == 400
    assert asset.status == AssetStatus.IN_USE
    assert db.audits == []


async def test_complete_refuses_unknown_method():
    db = _FakeDB()
    with pytest.raises(HTTPException) as excinfo:
        await svc.complete_disposal(db, _disposal(status="approved"), _asset(), APPROVER, method="burn")
    assert excinfo.value.status_code == 400


async def test_complete_refuses_already_scrapped_asset():
    db = _FakeDB()
    with pytest.raises(HTTPException) as excinfo:
        await svc.complete_disposal(
            db, _disposal(status="approved"), _asset(status=AssetStatus.SCRAPPED), APPROVER, method="sale"
        )
    assert excinfo.value.status_code == 400


# --------------------------------------------------------------------------- #
# Schema
# --------------------------------------------------------------------------- #
def test_disposal_response_is_camel_case():
    disposal = AssetDisposal(
        id=1,
        asset_id=1,
        status="approved",
        reason="损坏",
        residual_value=Decimal("12.30"),
        requested_by=7,
        approved_by=8,
        created_at=datetime(2026, 12, 25, 8, 0, tzinfo=timezone.utc),
    )
    payload = DisposalResponse(
        id=disposal.id,
        asset_id=disposal.asset_id,
        status=disposal.status,
        reason=disposal.reason,
        residual_value=disposal.residual_value,
        requested_by=disposal.requested_by,
        approved_by=disposal.approved_by,
        created_at=disposal.created_at,
    ).model_dump(by_alias=True)
    assert payload["assetId"] == 1
    assert payload["residualValue"] == 12.3
    assert payload["requestedBy"] == 7
    assert payload["approvedBy"] == 8
    assert payload["createdAt"] is not None
    assert "asset_id" not in payload


def test_create_schema_accepts_camel_case_body():
    payload = DisposalCreate.model_validate(
        {"assetId": 3, "reason": "老化", "method": "donation", "residualValue": 0}
    )
    assert payload.asset_id == 3
    assert payload.method == "donation"
    assert payload.residual_value == Decimal(0)
