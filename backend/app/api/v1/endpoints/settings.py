"""System settings, branding assets and the caller's own profile."""
from __future__ import annotations

import logging
import os
import uuid
from pathlib import Path

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import get_current_active_user, get_permission_context
from app.core.config import settings
from app.core.database import get_db
from app.core.rbac import PermissionContext
from app.core.security import (
    PasswordPolicyError,
    create_access_token,
    hash_password,
    validate_password_strength,
    verify_password,
)
from app.models.models import User
from app.models.system_settings import SystemSettings
from app.schemas.schemas import Token
from app.services.audit_service import log_action, snapshot

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/settings", tags=["系统设置"])

THEMES: dict[str, dict] = {
    "default": {
        "name": "默认主题",
        "primary": "#1AAD19",
        "success": "#07C160",
        "warning": "#FF991A",
        "danger": "#FA5151",
        "info": "#909399",
        "bg_color": "#F5F5F5",
        "bg_color_secondary": "#E8E8E8",
        "sidebar_color": "rgba(255, 255, 255, 0.9)",
        "sidebar_text": "#333333",
        "sidebar_active_bg": "rgba(26, 173, 25, 0.12)",
        "header_color": "#ffffff",
        "header_text": "#333333",
        "card_bg": "#ffffff",
        "text_primary": "#333333",
        "text_secondary": "#666666",
        "text_placeholder": "#64748B",
        "border_color": "#E5E5E5",
        "border_light": "#F0F0F0",
        "shadow": "0 2px 12px rgba(0,0,0,0.06)",
        "shadow_hover": "0 4px 16px rgba(0,0,0,0.1)",
    },
    "dark": {
        "name": "深色主题",
        "primary": "#07C160",
        "success": "#07C160",
        "warning": "#FF991A",
        "danger": "#FA5151",
        "info": "#909399",
        "bg_color": "#1F1F1F",
        "bg_color_secondary": "#2D2D2D",
        "sidebar_color": "#191919",
        "sidebar_text": "#E0E0E0",
        "sidebar_active_bg": "rgba(7,193,96,0.15)",
        "header_color": "#1F1F1F",
        "header_text": "#FFFFFF",
        "card_bg": "#252525",
        "text_primary": "#FFFFFF",
        "text_secondary": "#A0A0A0",
        "text_placeholder": "#9CA3AF",
        "border_color": "#3A3A3C",
        "border_light": "#2D2D2D",
        "shadow": "0 2px 8px rgba(0,0,0,0.3)",
        "shadow_hover": "0 4px 16px rgba(0,0,0,0.4)",
    },
}

_SETTINGS_FIELDS = [
    "system_name", "site_title", "site_description", "company_name",
    "contact_email", "contact_phone", "asset_code_prefix", "auto_backup",
    "backup_retention_days", "logo_url", "favicon_url", "announcement",
    "announcement_enabled",
]

_MAGIC_BYTES: dict[str, tuple[bytes, ...]] = {
    "png": (b"\x89PNG\r\n\x1a\n",),
    "jpg": (b"\xff\xd8\xff",),
    "jpeg": (b"\xff\xd8\xff",),
    "webp": (b"RIFF",),
    "ico": (b"\x00\x00\x01\x00",),
}


class SettingsUpdate(BaseModel):
    system_name: str | None = Field(default=None, max_length=200)
    site_title: str | None = Field(default=None, max_length=200)
    site_description: str | None = Field(default=None, max_length=2000)
    company_name: str | None = Field(default=None, max_length=200)
    contact_email: str | None = Field(default=None, max_length=100)
    contact_phone: str | None = Field(default=None, max_length=50)
    asset_code_prefix: str | None = Field(default=None, max_length=50)
    auto_backup: bool | None = None
    backup_retention_days: int | None = Field(default=None, ge=1, le=3650)
    logo_url: str | None = Field(default=None, max_length=500)
    favicon_url: str | None = Field(default=None, max_length=500)
    announcement: str | None = Field(default=None, max_length=2000)
    announcement_enabled: bool | None = None


class ProfileUpdate(BaseModel):
    email: str | None = Field(default=None, max_length=100)
    full_name: str | None = Field(default=None, max_length=100)


class PasswordChange(BaseModel):
    old_password: str
    new_password: str


async def _get_settings(db: AsyncSession) -> SystemSettings:
    """The singleton row is seeded at boot; create it defensively if missing."""
    row = await db.get(SystemSettings, 1)
    if row is None:
        row = SystemSettings(id=1)
        db.add(row)
        await db.commit()
        await db.refresh(row)
    return row


def _full_payload(row: SystemSettings) -> dict:
    return {
        "system_name": row.system_name,
        "site_title": row.site_title,
        "site_description": row.site_description,
        "company_name": row.company_name,
        "contact_email": row.contact_email,
        "contact_phone": row.contact_phone,
        "asset_code_prefix": row.asset_code_prefix,
        "auto_backup": row.auto_backup,
        "backup_retention_days": row.backup_retention_days,
        "logo_url": row.logo_url,
        "favicon_url": row.favicon_url,
        "announcement": row.announcement or "",
        "announcement_enabled": bool(row.announcement_enabled),
        "version": settings.VERSION,
    }


def _public_payload(row: SystemSettings) -> dict:
    """Branding only: safe to serve before authentication."""
    return {
        "system_name": row.system_name,
        "site_title": row.site_title,
        "site_description": row.site_description,
        "company_name": row.company_name,
        "logo_url": row.logo_url,
        "favicon_url": row.favicon_url,
        "announcement": row.announcement or "",
        "announcement_enabled": bool(row.announcement_enabled),
        "version": settings.VERSION,
    }


@router.get("/public")
async def get_public_settings(db: AsyncSession = Depends(get_db)) -> dict:
    return _public_payload(await _get_settings(db))


@router.get("")
async def get_settings(
    db: AsyncSession = Depends(get_db),
    _ctx: PermissionContext = Depends(get_permission_context),
) -> dict:
    return _full_payload(await _get_settings(db))


@router.put("")
async def update_settings(
    payload: SettingsUpdate,
    db: AsyncSession = Depends(get_db),
    actor: User = Depends(get_current_active_user),
    _ctx: PermissionContext = Depends(get_permission_context),
) -> dict:
    row = await _get_settings(db)
    before = snapshot(row, _SETTINGS_FIELDS)

    for key, value in payload.model_dump(exclude_unset=True).items():
        setattr(row, key, value)

    await log_action(
        db,
        biz_type="settings",
        biz_id=row.id,
        action="UPDATE",
        actor=actor,
        before=before,
        after=snapshot(row, _SETTINGS_FIELDS),
        summary="更新系统设置",
    )
    await db.commit()
    await db.refresh(row)
    return {"message": "设置已更新", "settings": _full_payload(row)}


@router.get("/themes")
async def get_themes(
    _ctx: PermissionContext = Depends(get_permission_context),
) -> dict:
    return THEMES


@router.get("/theme")
async def get_current_theme(
    _ctx: PermissionContext = Depends(get_permission_context),
) -> dict:
    return THEMES["default"]


@router.get("/asset-codes")
async def get_asset_code_config(
    db: AsyncSession = Depends(get_db),
    _ctx: PermissionContext = Depends(get_permission_context),
) -> dict:
    row = await _get_settings(db)
    prefix = row.asset_code_prefix or "ASSET"
    return {"prefix": prefix, "example": f"{prefix}-202612-000001"}


@router.get("/profile")
async def get_user_profile(
    current_user: User = Depends(get_current_active_user),
) -> dict:
    return {
        "id": current_user.id,
        "username": current_user.username,
        "email": current_user.email,
        "full_name": current_user.full_name,
        "is_superuser": current_user.is_superuser,
    }


@router.put("/profile")
async def update_user_profile(
    profile_data: ProfileUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
) -> dict:
    if profile_data.full_name is not None:
        current_user.full_name = profile_data.full_name
    if profile_data.email is not None and profile_data.email != current_user.email:
        taken = await db.execute(
            select(User.id).where(User.email == profile_data.email, User.id != current_user.id)
        )
        if taken.scalar_one_or_none() is not None:
            raise HTTPException(status_code=409, detail="邮箱已被使用")
        current_user.email = profile_data.email

    await log_action(
        db,
        biz_type="users",
        biz_id=current_user.id,
        action="PROFILE_UPDATE",
        actor=current_user,
        summary=f"更新个人资料：{current_user.username}",
    )
    await db.commit()
    return {"message": "个人信息已更新"}


@router.put("/password", response_model=Token)
async def change_current_password(
    payload: PasswordChange,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
) -> Token:
    if not verify_password(payload.old_password, current_user.hashed_password):
        raise HTTPException(status_code=400, detail="原密码错误")

    try:
        validate_password_strength(payload.new_password)
    except PasswordPolicyError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    current_user.hashed_password = hash_password(payload.new_password)
    current_user.password_change_required = False
    current_user.token_version = (current_user.token_version or 0) + 1

    token, _jti, _exp = create_access_token(
        subject=current_user.id,
        username=current_user.username,
        token_version=current_user.token_version,
    )
    await log_action(
        db,
        biz_type="users",
        biz_id=current_user.id,
        action="PASSWORD_CHANGE",
        actor=current_user,
        summary=f"用户修改密码：{current_user.username}",
    )
    await db.commit()
    return Token(access_token=token, password_change_required=False)


async def _save_branding_upload(file: UploadFile, kind: str) -> str:
    """Validate by magic bytes (not by the client-supplied name or MIME type)."""
    content = await file.read(settings.UPLOAD_MAX_BYTES + 1)
    if not content:
        raise HTTPException(status_code=400, detail="文件为空")
    if len(content) > settings.UPLOAD_MAX_BYTES:
        raise HTTPException(
            status_code=413,
            detail=f"文件过大，最大 {settings.UPLOAD_MAX_BYTES // (1024 * 1024)} MB",
        )

    extension = None
    for ext, signatures in _MAGIC_BYTES.items():
        if any(content.startswith(sig) for sig in signatures):
            if ext == "webp" and content[8:12] != b"WEBP":
                continue
            extension = ext
            break
    if extension is None or extension not in settings.UPLOAD_ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=400, detail="仅支持 PNG / JPEG / WebP / ICO 图片（不接受 SVG）"
        )

    directory = Path(settings.STATIC_DIR)
    directory.mkdir(parents=True, exist_ok=True)
    filename = f"{kind}_{uuid.uuid4().hex}.{extension}"
    (directory / filename).write_bytes(content)
    return f"/static/{filename}"


@router.post("/upload-logo")
async def upload_logo(
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
    actor: User = Depends(get_current_active_user),
    _ctx: PermissionContext = Depends(get_permission_context),
) -> dict:
    url = await _save_branding_upload(file, "logo")
    row = await _get_settings(db)
    row.logo_url = url
    await log_action(
        db,
        biz_type="settings",
        biz_id=row.id,
        action="UPLOAD_LOGO",
        actor=actor,
        after={"logo_url": url},
        summary="上传站点 Logo",
    )
    await db.commit()
    return {"url": url}


@router.post("/upload-favicon")
async def upload_favicon(
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
    actor: User = Depends(get_current_active_user),
    _ctx: PermissionContext = Depends(get_permission_context),
) -> dict:
    url = await _save_branding_upload(file, "favicon")
    row = await _get_settings(db)
    row.favicon_url = url
    await log_action(
        db,
        biz_type="settings",
        biz_id=row.id,
        action="UPLOAD_FAVICON",
        actor=actor,
        after={"favicon_url": url},
        summary="上传站点图标",
    )
    await db.commit()
    return {"url": url}


@router.get("/static/{filename}")
async def get_static_file(filename: str) -> FileResponse:
    """Serve a branding asset by exact file name (no traversal, no listing)."""
    if "/" in filename or "\\" in filename or filename.startswith("."):
        raise HTTPException(status_code=400, detail="无效的文件名")

    root = Path(settings.STATIC_DIR).resolve()
    target = (root / filename).resolve()
    if root != target.parent:
        raise HTTPException(status_code=400, detail="无效的文件路径")
    if not target.is_file():
        raise HTTPException(status_code=404, detail="文件不存在")

    return FileResponse(target, headers={"X-Content-Type-Options": "nosniff"})


# Keep `os` referenced for callers that patch STATIC_DIR in tests.
STATIC_DIR = os.environ.get("STATIC_DIR", settings.STATIC_DIR)
