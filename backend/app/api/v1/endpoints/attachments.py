"""Asset attachment endpoints (invoices, contracts, warranty scans, photos).

Files live outside the public static directory and are only reachable through
the authenticated download endpoint, which re-checks the caller's data scope on
every request. Out-of-scope assets answer 404 so their existence is not
disclosed. The router carries no prefix: it registers both
``/assets/{asset_id}/attachments`` and ``/attachments/{attachment_id}``.
"""
from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import get_current_active_user, get_permission_context
from app.core.config import settings
from app.core.database import get_db
from app.core.rbac import PermissionContext, ensure_asset_visible
from app.models.lifecycle import AssetAttachment
from app.models.models import Asset, User
from app.schemas.lifecycle import AttachmentListResponse, AttachmentResponse
from app.services import attachment_service

logger = logging.getLogger(__name__)
router = APIRouter(tags=["资产附件"])


async def _get_visible_asset(
    db: AsyncSession, ctx: PermissionContext, asset_id: int
) -> Asset:
    """Resolve the asset and enforce the caller's data scope (404 when hidden)."""
    asset = await db.scalar(select(Asset).where(Asset.id == asset_id))
    if asset is None:
        raise HTTPException(status_code=404, detail="资产不存在")
    await ensure_asset_visible(db, ctx, asset)
    return asset


async def _get_attachment_or_404(
    db: AsyncSession, ctx: PermissionContext, attachment_id: int
) -> tuple[AssetAttachment, Asset]:
    """Load the attachment *and* re-check its asset against the caller's scope."""
    attachment = await db.scalar(
        select(AssetAttachment).where(AssetAttachment.id == attachment_id)
    )
    if attachment is None:
        raise HTTPException(status_code=404, detail="附件不存在")
    # Soft-deleted assets are hidden by the session filter, so a missing asset
    # means the attachment is no longer reachable either.
    asset = await db.scalar(select(Asset).where(Asset.id == attachment.asset_id))
    if asset is None:
        raise HTTPException(status_code=404, detail="附件不存在")
    await ensure_asset_visible(db, ctx, asset)
    return attachment, asset


@router.post(
    "/assets/{asset_id}/attachments",
    response_model=AttachmentResponse,
    status_code=201,
)
async def upload_asset_attachment(
    asset_id: int,
    file: UploadFile = File(..., description="附件文件"),
    kind: str = Form("other", description="invoice|contract|warranty|photo|other"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
    ctx: PermissionContext = Depends(get_permission_context),
):
    """上传资产附件：扩展名白名单 + 大小上限 + 魔数校验，随机文件名落盘"""
    asset = await _get_visible_asset(db, ctx, asset_id)
    if kind not in attachment_service.KINDS:
        raise HTTPException(status_code=400, detail="无效的附件类型")

    # Read at most one byte more than allowed so an oversized upload is
    # detected without buffering the whole request body.
    data = await file.read(settings.ATTACHMENT_MAX_BYTES + 1)
    upload = attachment_service.validate_upload(
        file.filename,
        data,
        allowed_extensions=settings.ATTACHMENT_ALLOWED_EXTENSIONS,
        max_bytes=settings.ATTACHMENT_MAX_BYTES,
    )

    stored_name = attachment_service.store_bytes(
        settings.ATTACHMENT_DIR, upload.extension, data
    )
    try:
        attachment = await attachment_service.create_attachment(
            db,
            asset=asset,
            upload=upload,
            stored_name=stored_name,
            kind=kind,
            actor=current_user,
        )
        await db.commit()
    except Exception:
        await db.rollback()
        # The row was not persisted, so the file must not stay behind either.
        attachment_service.remove_stored(settings.ATTACHMENT_DIR, stored_name)
        raise
    await db.refresh(attachment)
    return attachment_service.to_response(attachment)


@router.get("/assets/{asset_id}/attachments", response_model=AttachmentListResponse)
async def list_asset_attachments(
    asset_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
    ctx: PermissionContext = Depends(get_permission_context),
):
    """获取资产附件列表（按上传时间倒序）"""
    asset = await _get_visible_asset(db, ctx, asset_id)
    rows = (
        await db.execute(
            select(AssetAttachment)
            .where(AssetAttachment.asset_id == asset.id)
            .order_by(AssetAttachment.created_at.desc(), AssetAttachment.id.desc())
        )
    ).scalars().all()
    return {
        "total": len(rows),
        "items": [attachment_service.to_response(row) for row in rows],
    }


@router.get("/attachments/{attachment_id}/download")
async def download_attachment(
    attachment_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
    ctx: PermissionContext = Depends(get_permission_context),
):
    """下载附件（重新校验资产数据范围，始终以 attachment 方式下发）"""
    attachment, _asset = await _get_attachment_or_404(db, ctx, attachment_id)
    path = attachment_service.stored_path(settings.ATTACHMENT_DIR, attachment.stored_name)
    if not path.is_file():
        raise HTTPException(status_code=404, detail="附件文件不存在")
    return FileResponse(
        path,
        media_type=attachment.content_type,
        filename=attachment.original_name,
        content_disposition_type="attachment",
        headers={"X-Content-Type-Options": "nosniff"},
    )


@router.delete("/attachments/{attachment_id}")
async def delete_attachment(
    attachment_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
    ctx: PermissionContext = Depends(get_permission_context),
):
    """删除附件：先删记录并提交，再删物理文件，避免事务回滚后留下死链"""
    attachment, asset = await _get_attachment_or_404(db, ctx, attachment_id)
    stored_name = attachment.stored_name
    await attachment_service.delete_attachment(
        db, attachment=attachment, asset=asset, actor=current_user
    )
    await db.commit()
    attachment_service.remove_stored(settings.ATTACHMENT_DIR, stored_name)
    return {"message": "删除成功"}
