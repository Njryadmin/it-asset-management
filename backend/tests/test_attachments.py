"""Attachment validation, storage and presentation (no database, no app import)."""
from __future__ import annotations

import hashlib
import re
from datetime import datetime, timezone

import pytest
from fastapi import HTTPException

from app.models.audit_log import AuditLog
from app.models.lifecycle import AssetAttachment
from app.schemas.lifecycle import AttachmentResponse
from app.services import attachment_service as svc

ALLOWED = ["pdf", "png", "jpg", "jpeg", "webp", "csv", "xlsx"]
MAX_BYTES = 1024 * 1024

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 16
PDF = b"%PDF-1.7\n" + b"0" * 16
JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 16
WEBP = b"RIFF" + (16).to_bytes(4, "little") + b"WEBP" + b"\x00" * 8
XLSX = b"PK\x03\x04" + b"\x00" * 16
CSV = "资产编号,名称\nA-1,笔记本\n".encode()


class _FakeAsset:
    id = 42
    name = "笔记本"
    asset_code = "AST-202612-000001"


class _Actor:
    id = 7
    username = "alice"
    full_name = "爱丽丝"


class _FakeDB:
    def __init__(self) -> None:
        self.added: list = []
        self.deleted: list = []
        self.flushed = 0

    def add(self, obj) -> None:
        self.added.append(obj)

    async def flush(self) -> None:
        self.flushed += 1

    async def delete(self, obj) -> None:
        self.deleted.append(obj)

    @property
    def audits(self) -> list[AuditLog]:
        return [obj for obj in self.added if isinstance(obj, AuditLog)]

    @property
    def attachments(self) -> list[AssetAttachment]:
        return [obj for obj in self.added if isinstance(obj, AssetAttachment)]


# --------------------------------------------------------------------------- #
# Validation
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize(
    "name,data,content_type",
    [
        ("发票.pdf", PDF, "application/pdf"),
        ("photo.png", PNG, "image/png"),
        ("photo.jpg", JPEG, "image/jpeg"),
        ("photo.JPEG", JPEG, "image/jpeg"),
        ("banner.webp", WEBP, "image/webp"),
        ("台账.xlsx", XLSX, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
        ("台账.csv", CSV, "text/csv"),
        ("台账.csv", b"\xef\xbb\xbf" + CSV, "text/csv"),  # UTF-8 BOM (Excel export)
    ],
)
def test_validate_upload_accepts_declared_types(name, data, content_type):
    upload = svc.validate_upload(name, data, allowed_extensions=ALLOWED, max_bytes=MAX_BYTES)
    assert upload.content_type == content_type
    assert upload.size_bytes == len(data)
    assert upload.sha256 == hashlib.sha256(data).hexdigest()
    assert upload.extension == svc.file_extension(upload.original_name)


@pytest.mark.parametrize(
    "name,data,status_code",
    [
        ("notes.txt", b"hello world", 400),  # extension not whitelisted
        ("payload.exe", b"MZ\x90\x00", 400),
        ("noext", PDF, 400),  # no extension
        ("", PDF, 400),  # empty name
        ("empty.pdf", b"", 400),  # empty body
        ("invoice.pdf", PNG, 400),  # extension / magic mismatch
        ("invoice.pdf", b"MZ\x90\x00\x03\x00", 400),  # renamed executable
        ("photo.png", b"<html><script>alert(1)</script></html>", 400),
        ("banner.webp", b"RIFF" + (16).to_bytes(4, "little") + b"AVI " + b"\x00" * 8, 400),
        ("data.csv", b"a,b\x00c", 400),  # NUL byte is not text
    ],
)
def test_validate_upload_rejects_bad_input(name, data, status_code):
    with pytest.raises(HTTPException) as excinfo:
        svc.validate_upload(name, data, allowed_extensions=ALLOWED, max_bytes=MAX_BYTES)
    assert excinfo.value.status_code == status_code


def test_size_limit_is_enforced():
    with pytest.raises(HTTPException) as excinfo:
        svc.validate_upload("big.pdf", PDF + b"0" * 64, allowed_extensions=ALLOWED, max_bytes=32)
    assert excinfo.value.status_code == 413


def test_extension_whitelist_comes_from_settings_argument():
    with pytest.raises(HTTPException) as excinfo:
        svc.validate_upload("台账.csv", CSV, allowed_extensions=["pdf"], max_bytes=MAX_BYTES)
    assert excinfo.value.status_code == 400


def test_original_name_is_sanitised():
    assert svc.safe_original_name("C:\\temp\\发票.PDF") == "发票.PDF"
    assert svc.safe_original_name("../../etc/passwd") == "passwd"
    assert svc.safe_original_name("bad\x00\x1fname.pdf") == "badname.pdf"
    long_name = "a" * 400 + ".pdf"
    trimmed = svc.safe_original_name(long_name)
    assert len(trimmed) == 255
    assert trimmed.endswith(".pdf")


def test_sanitised_name_that_has_no_basename_is_refused():
    with pytest.raises(HTTPException) as excinfo:
        svc.safe_original_name("..")
    assert excinfo.value.status_code == 400


# --------------------------------------------------------------------------- #
# Storage
# --------------------------------------------------------------------------- #
def test_store_bytes_uses_a_random_name(tmp_path):
    stored = svc.store_bytes(str(tmp_path), "pdf", PDF)
    assert re.fullmatch(r"[0-9a-f]{32}\.pdf", stored)
    assert (tmp_path / stored).read_bytes() == PDF
    # nothing half-written is left behind
    assert [p.name for p in tmp_path.iterdir()] == [stored]


def test_remove_stored_is_idempotent(tmp_path):
    stored = svc.store_bytes(str(tmp_path), "png", PNG)
    assert svc.remove_stored(str(tmp_path), stored) is True
    assert not (tmp_path / stored).exists()
    assert svc.remove_stored(str(tmp_path), stored) is False


def test_stored_path_rejects_traversal(tmp_path):
    (tmp_path / "sub").mkdir()
    with pytest.raises(HTTPException) as excinfo:
        svc.stored_path(str(tmp_path), "../outside.pdf")
    assert excinfo.value.status_code == 404


# --------------------------------------------------------------------------- #
# Database helpers
# --------------------------------------------------------------------------- #
async def test_create_attachment_records_metadata_and_audit():
    db = _FakeDB()
    upload = svc.validate_upload("发票.pdf", PDF, allowed_extensions=ALLOWED, max_bytes=MAX_BYTES)
    attachment = await svc.create_attachment(
        db,
        asset=_FakeAsset(),
        upload=upload,
        stored_name="deadbeef.pdf",
        kind="invoice",
        actor=_Actor(),
    )

    assert attachment.asset_id == 42
    assert attachment.kind == "invoice"
    assert attachment.original_name == "发票.pdf"
    assert attachment.stored_name == "deadbeef.pdf"
    assert attachment.content_type == "application/pdf"
    assert attachment.size_bytes == len(PDF)
    assert attachment.sha256 == hashlib.sha256(PDF).hexdigest()
    assert attachment.uploaded_by == 7
    assert db.attachments == [attachment]

    audits = db.audits
    assert len(audits) == 1
    assert audits[0].biz_type == "asset_attachments"
    assert audits[0].action == "UPLOAD"
    assert audits[0].asset_code == "AST-202612-000001"
    assert audits[0].after_state["original_name"] == "发票.pdf"
    assert "deadbeef.pdf" not in str(audits[0].after_state)  # storage name not audited


async def test_create_attachment_defaults_kind_to_other():
    db = _FakeDB()
    upload = svc.validate_upload("照片.png", PNG, allowed_extensions=ALLOWED, max_bytes=MAX_BYTES)
    attachment = await svc.create_attachment(
        db, asset=_FakeAsset(), upload=upload, stored_name="a.png", kind=None, actor=_Actor()
    )
    assert attachment.kind == "other"


async def test_create_attachment_rejects_unknown_kind():
    db = _FakeDB()
    upload = svc.validate_upload("a.pdf", PDF, allowed_extensions=ALLOWED, max_bytes=MAX_BYTES)
    with pytest.raises(HTTPException) as excinfo:
        await svc.create_attachment(
            db,
            asset=_FakeAsset(),
            upload=upload,
            stored_name="a.pdf",
            kind="secret",
            actor=_Actor(),
        )
    assert excinfo.value.status_code == 400


async def test_delete_attachment_deletes_row_and_audits():
    db = _FakeDB()
    attachment = AssetAttachment(
        id=5,
        asset_id=42,
        kind="invoice",
        original_name="发票.pdf",
        stored_name="deadbeef.pdf",
        content_type="application/pdf",
        size_bytes=len(PDF),
        sha256=hashlib.sha256(PDF).hexdigest(),
        uploaded_by=7,
    )
    await svc.delete_attachment(
        db, attachment=attachment, asset=_FakeAsset(), actor=_Actor()
    )
    assert db.deleted == [attachment]
    audits = db.audits
    assert len(audits) == 1
    assert audits[0].biz_type == "asset_attachments"
    assert audits[0].action == "DELETE"
    assert audits[0].before_state["original_name"] == "发票.pdf"
    assert audits[0].biz_id == 5


def test_response_is_camel_case():
    attachment = AssetAttachment(
        id=5,
        asset_id=42,
        kind="photo",
        original_name="照片.png",
        content_type="image/png",
        size_bytes=10,
        uploaded_by=7,
        created_at=datetime(2026, 12, 25, 8, 0, tzinfo=timezone.utc),
    )
    payload = svc.to_response(attachment).model_dump(by_alias=True)
    assert set(payload) == {
        "id",
        "assetId",
        "kind",
        "originalName",
        "contentType",
        "sizeBytes",
        "createdAt",
        "uploadedBy",
    }
    assert payload["assetId"] == 42
    assert payload["originalName"] == "照片.png"


def test_camel_case_schema_accepts_snake_case_input():
    # populate_by_name keeps scripted callers (snake_case) working too.
    attachment = AttachmentResponse(asset_id=42, id=1, kind="other", original_name="a.png",
                                    content_type="image/png", size_bytes=1)
    assert attachment.model_dump(by_alias=True)["assetId"] == 42
