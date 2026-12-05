"""Notification campaign media library.

Banner images are uploaded once to object storage (R2 in production) and reused
across campaigns. The gallery is the source of truth; campaigns store the durable
public URL returned here so push payloads never depend on a short-lived signed URL.
"""

from __future__ import annotations

import io
import logging
import re
import uuid
from pathlib import Path
from typing import Any, Dict, List

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status
from fastapi.responses import Response
from PIL import Image
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.app.config import settings
from backend.app.db.base import get_iso_now
from backend.app.db.models import CampaignMedia, NotificationCampaign
from backend.app.db.session import get_db
from backend.app.services.auth import require_root_admin
from backend.app.services.storage import get_storage_service

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/campaigns/media", tags=["Campaign Media"])

MAX_IMAGE_BYTES = 3 * 1024 * 1024  # 3 MB upload ceiling; UI recommends < 300 KB
ALLOWED_FORMATS = {
    "PNG": ("png", "image/png"),
    "JPEG": ("jpg", "image/jpeg"),
    "WEBP": ("webp", "image/webp"),
}
CACHE_HEADERS = {"Cache-Control": "public, max-age=31536000, immutable"}


def media_public_url(media_id: str) -> str:
    """Durable absolute URL embedded in push payloads and campaign records."""
    return f"{settings.PUBLIC_API_BASE_URL}/api/campaigns/media/{media_id}/image"


def _media_dict(media: CampaignMedia) -> Dict[str, Any]:
    return {
        "id": media.id,
        "url": media_public_url(media.id),
        "filename": media.filename,
        "content_type": media.content_type,
        "size_bytes": media.size_bytes,
        "width": media.width,
        "height": media.height,
        "uploaded_by": media.uploaded_by,
        "created_at": media.created_at,
    }


def _safe_filename(original: str | None, ext: str) -> str:
    base = Path(original or f"banner.{ext}").name
    stem = re.sub(r"[^A-Za-z0-9._-]+", "-", Path(base).stem).strip("-._")[:60]
    return f"{stem or 'banner'}.{ext}"


@router.get("")
def list_media(
    limit: int = 100,
    current_user: Dict[str, Any] = Depends(require_root_admin),
    db: Session = Depends(get_db),
) -> List[Dict[str, Any]]:
    """Gallery listing, newest first."""
    limit = max(1, min(limit, 200))
    rows = db.scalars(
        select(CampaignMedia).order_by(CampaignMedia.created_at.desc()).limit(limit)
    ).all()
    return [_media_dict(m) for m in rows]


@router.post("", status_code=status.HTTP_201_CREATED)
async def upload_media(
    file: UploadFile = File(...),
    current_user: Dict[str, Any] = Depends(require_root_admin),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    data = await file.read()
    if not data:
        raise HTTPException(status_code=400, detail="The uploaded file is empty.")
    if len(data) > MAX_IMAGE_BYTES:
        raise HTTPException(
            status_code=413,
            detail=f"Image is too large ({len(data) // 1024} KB). Maximum is {MAX_IMAGE_BYTES // (1024 * 1024)} MB.",
        )

    try:
        probe = Image.open(io.BytesIO(data))
        probe.verify()
        image = Image.open(io.BytesIO(data))
        width, height = image.size
        image_format = (image.format or "").upper()
    except Exception:
        raise HTTPException(status_code=400, detail="Could not read that file as an image.")

    if image_format not in ALLOWED_FORMATS:
        raise HTTPException(
            status_code=400,
            detail="Only PNG, JPEG or WEBP images are supported.",
        )
    if width < 1 or height < 1:
        raise HTTPException(status_code=400, detail="Image has invalid dimensions.")

    ext, content_type = ALLOWED_FORMATS[image_format]
    media_id = f"cm_{uuid.uuid4().hex[:12]}"
    safe_name = _safe_filename(file.filename, ext)
    storage_key = f"campaigns/media/{media_id}/{safe_name}"

    try:
        get_storage_service().upload_file(data, storage_key, content_type=content_type)
    except Exception as exc:
        logger.error("Campaign media upload failed for %s: %s", storage_key, exc)
        raise HTTPException(status_code=500, detail="Could not store the image. Please try again.")

    media = CampaignMedia(
        id=media_id,
        storage_key=storage_key,
        filename=safe_name,
        content_type=content_type,
        size_bytes=len(data),
        width=width,
        height=height,
        uploaded_by=current_user.get("sub"),
        created_at=get_iso_now(),
    )
    db.add(media)
    db.commit()
    return _media_dict(media)


@router.delete("/{media_id}")
def delete_media(
    media_id: str,
    current_user: Dict[str, Any] = Depends(require_root_admin),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    media = db.scalar(select(CampaignMedia).where(CampaignMedia.id == media_id))
    if not media:
        raise HTTPException(status_code=404, detail="Image not found.")

    in_use = db.scalar(
        select(func.count(NotificationCampaign.id)).where(
            NotificationCampaign.image_url.like(f"%{media_id}%")
        )
    ) or 0
    if in_use:
        raise HTTPException(
            status_code=409,
            detail=f"This image is used by {in_use} campaign(s) and cannot be deleted.",
        )

    try:
        get_storage_service().delete_file(media.storage_key)
    except Exception as exc:
        logger.warning("Campaign media delete failed for %s: %s", media.storage_key, exc)
    db.delete(media)
    db.commit()
    return {"status": "deleted", "id": media_id}


@router.get("/{media_id}/image")
def serve_media_image(media_id: str, db: Session = Depends(get_db)) -> Response:
    """Public, cacheable image endpoint used by web push and the gallery.

    No auth by design: push clients fetch this outside an authenticated session.
    Keys are opaque and images are non-sensitive marketing banners.
    """
    media = db.scalar(select(CampaignMedia).where(CampaignMedia.id == media_id))
    if not media:
        raise HTTPException(status_code=404, detail="Image not found.")
    try:
        data = get_storage_service().download_file(media.storage_key)
    except Exception:
        raise HTTPException(status_code=404, detail="Image is unavailable.")
    return Response(
        content=data,
        media_type=media.content_type,
        headers={**CACHE_HEADERS, "ETag": f'"{media.id}"'},
    )
