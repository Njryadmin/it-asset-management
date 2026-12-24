"""Attachment validation, storage and audit.

Files are never stored under their original name: the stored name is
``uuid4().hex + "." + extension`` inside ``settings.ATTACHMENT_DIR`` and the
original name is kept in the database only for Content-Disposition. The type is
decided by the extension whitelist *and* the magic bytes, so a renamed
executable cannot be uploaded as an "invoice". Every write leaves an audit entry
in the caller's transaction (the service never commits).
"""
from __future__ import annotations

import hashlib
import logging
import os
import re
import uuid
from dataclasses import dataclass
from pathlib import Path

from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.lifecycle import AssetAttachment
from app.schemas.lifecycle import AttachmentResponse
from app.services.audit_service import log_action, snapshot

logger = logging.getLogger(__name__)

BIZ_TYPE = "asset_attachments"
KINDS: tuple[str, ...] = ("invoice", "contract", "warranty", "photo", "other")
DEFAULT_KIND = "other"

# Extension -> canonical content type. The client-supplied MIME type is ignored.
CONTENT_TYPES: dict[str, str] = {
    "pdf": "application/pdf",
    "png": "image/png",
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "webp": "image/webp",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "csv": "text/csv",
}

SNAPSHOT_FIELDS = [
    "asset_id",
    "kind",
    "original_name",
    "content_type",
    "size_bytes",
    "sha256",
    "uploaded_by",
]

_CONTROL_CHARS = re.compile(r"[\x00-\x1f\x7f]")
_MAX_NAME_LENGTH = 255


@dataclass(frozen=True)
class ValidatedUpload:
    """Result of validating a client upload before anything is written."""

    original_name: str
    extension: str
    content_type: str
    size_bytes: int
    sha256: str


# --------------------------------------------------------------------------- #
# Validation
# --------------------------------------------------------------------------- #
def safe_original_name(filename: str | None) -> str:
    """Keep only the base name, strip control characters, cap at 255 chars."""
    name = (filename or "").replace("\\", "/").split("/")[-1]
    name = _CONTROL_CHARS.sub("", name).strip()
    if not name or name in {".", ".."}:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="文件名不能为空")
    if len(name) > _MAX_NAME_LENGTH:
        stem, dot, ext = name.rpartition(".")
        if dot and 0 < len(ext) <= 15:
            name = f"{stem[: _MAX_NAME_LENGTH - len(ext) - 1]}.{ext}"
        else:
            name = name[:_MAX_NAME_LENGTH]
    return name


def file_extension(original_name: str) -> str:
    _, dot, ext = original_name.rpartition(".")
    return ext.lower() if dot else ""


def normalize_extensions(extensions: list[str] | tuple[str, ...]) -> set[str]:
    return {str(ext).lower().lstrip(".") for ext in extensions if str(ext).strip()}


def magic_matches(extension: str, head: bytes, data: bytes | None = None) -> bool:
    """True when the leading bytes really are the declared file type."""
    if extension == "pdf":
        return head.startswith(b"%PDF")
    if extension == "png":
        return head.startswith(b"\x89PNG\r\n\x1a\n")
    if extension in ("jpg", "jpeg"):
        return head.startswith(b"\xff\xd8\xff")
    if extension == "webp":
        return len(head) >= 12 and head[:4] == b"RIFF" and head[8:12] == b"WEBP"
    if extension == "xlsx":
        return head.startswith(b"PK\x03\x04")
    if extension == "csv":
        return _looks_like_text(data if data is not None else head)
    return False


def _looks_like_text(data: bytes) -> bool:
    """CSV has no magic number: no NUL byte and decodable as text."""
    if not data or b"\x00" in data:
        return False
    for encoding in ("utf-8-sig", "gb18030"):
        try:
            data.decode(encoding)
            return True
        except UnicodeDecodeError:
            continue
    return False


def validate_upload(
    filename: str | None,
    data: bytes,
    *,
    allowed_extensions: list[str] | tuple[str, ...],
    max_bytes: int,
) -> ValidatedUpload:
    """Whitelist + size + magic bytes. Raises HTTPException (400/413)."""
    original_name = safe_original_name(filename)
    extension = file_extension(original_name)
    allowed = normalize_extensions(allowed_extensions)
    if not extension or extension not in allowed:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"不支持的附件类型，仅允许：{'、'.join(sorted(allowed))}",
        )
    size = len(data)
    if size == 0:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="文件内容为空")
    if size > max_bytes:
        raise HTTPException(
            status_code=413,  # Payload Too Large (same literal as settings.py)
            detail=f"文件过大，最大 {max_bytes // (1024 * 1024)} MB",
        )
    if not magic_matches(extension, data[:64], data):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="文件内容与扩展名不符，已拒绝上传",
        )
    return ValidatedUpload(
        original_name=original_name,
        extension=extension,
        content_type=CONTENT_TYPES.get(extension, "application/octet-stream"),
        size_bytes=size,
        sha256=hashlib.sha256(data).hexdigest(),
    )


# --------------------------------------------------------------------------- #
# Storage
# --------------------------------------------------------------------------- #
def ensure_storage_dir(directory: str) -> Path:
    path = Path(directory)
    path.mkdir(parents=True, exist_ok=True)
    return path


def stored_path(directory: str, stored_name: str) -> Path:
    """Resolve a stored name inside the storage directory (no path traversal)."""
    base = Path(directory).resolve()
    candidate = (base / stored_name).resolve()
    if candidate.parent != base:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="附件文件不存在")
    return candidate


def store_bytes(directory: str, extension: str, data: bytes) -> str:
    """Write the bytes under a random name, returning the stored file name.

    Written to a temporary file first and renamed, so a crash mid-write never
    leaves a half file under the final name.
    """
    folder = ensure_storage_dir(directory)
    stored_name = f"{uuid.uuid4().hex}.{extension}"
    target = folder / stored_name
    temp = folder / f".{stored_name}.part"
    try:
        with open(temp, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp, target)
    finally:
        if temp.exists():
            temp.unlink(missing_ok=True)
    return stored_name


def remove_stored(directory: str, stored_name: str) -> bool:
    """Delete the stored file; returns False when it was already gone."""
    path = stored_path(directory, stored_name)
    try:
        path.unlink()
        return True
    except FileNotFoundError:
        logger.warning("附件文件已不存在，跳过删除：%s", stored_name)
        return False


# --------------------------------------------------------------------------- #
# Database
# --------------------------------------------------------------------------- #
def to_response(attachment: AssetAttachment) -> AttachmentResponse:
    return AttachmentResponse(
        id=attachment.id,
        asset_id=attachment.asset_id,
        kind=attachment.kind,
        original_name=attachment.original_name,
        content_type=attachment.content_type,
        size_bytes=attachment.size_bytes,
        created_at=attachment.created_at,
        uploaded_by=attachment.uploaded_by,
    )


def _actor_label(actor: object) -> str | None:
    return getattr(actor, "full_name", None) or getattr(actor, "username", None)


async def create_attachment(
    db: AsyncSession,
    *,
    asset,
    upload: ValidatedUpload,
    stored_name: str,
    kind: str | None,
    actor,
) -> AssetAttachment:
    """Insert the attachment row and write the audit entry (no commit)."""
    resolved_kind = (kind or DEFAULT_KIND).strip() or DEFAULT_KIND
    if resolved_kind not in KINDS:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="无效的附件类型")

    attachment = AssetAttachment(
        asset_id=asset.id,
        kind=resolved_kind,
        original_name=upload.original_name,
        stored_name=stored_name,
        content_type=upload.content_type,
        size_bytes=upload.size_bytes,
        sha256=upload.sha256,
        uploaded_by=getattr(actor, "id", None),
    )
    db.add(attachment)
    await db.flush()

    await log_action(
        db,
        biz_type=BIZ_TYPE,
        biz_id=attachment.id,
        action="UPLOAD",
        actor=actor,
        after=snapshot(attachment, SNAPSHOT_FIELDS),
        asset_code=asset.asset_code,
        summary=f"上传资产附件：{asset.name}（{upload.original_name}）",
    )
    return attachment


async def delete_attachment(
    db: AsyncSession,
    *,
    attachment: AssetAttachment,
    asset,
    actor,
) -> dict:
    """Delete the row and write the audit entry (no commit).

    The caller commits first and removes the file afterwards: a rolled-back
    transaction must not leave a live row pointing at a deleted file.
    """
    before = snapshot(attachment, SNAPSHOT_FIELDS)
    await db.delete(attachment)
    await log_action(
        db,
        biz_type=BIZ_TYPE,
        biz_id=attachment.id,
        action="DELETE",
        actor=actor,
        before=before,
        asset_code=asset.asset_code,
        summary=f"删除资产附件：{asset.name}（{attachment.original_name}）",
    )
    return before
