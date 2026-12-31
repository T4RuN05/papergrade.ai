"""Student & Parent Resources Library routes (`/api/resources/*`).

Serves institute-scoped, branch-scoped, and batch-scoped educational documents
stored in `kb_documents` (unified with Mark AI Knowledge Base):
- `GET /api/resources`: lists student-visible resources with archived files.
- `GET /api/resources/{doc_id}/file`: full file access (`?format=json` presigned R2 URL,
  or local `FileResponse` with native HTTP Range support).
- `GET /api/resources/{doc_id}/page/{page_number}`: fast single-page PDF slice via
  PyMuPDF (`fitz`) with local LRU disk caching for Mark AI citation slide-in viewer.
"""

from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import fitz
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse, RedirectResponse
from sqlalchemy import and_, exists, or_, select
from sqlalchemy.orm import Session

from backend.app.config import settings
from backend.app.db.models import (
    Batch,
    Branch,
    KbDocument,
    KbDocumentInstitute,
    ParentStudent,
    Student,
)
from backend.app.db.session import get_db
from backend.app.services.auth import get_current_user
from backend.app.services.institute_settings_service import get_institute_settings
from backend.app.services.kb_ingestion_service import CONTENT_TYPES_BY_EXT
from backend.app.services.storage import (
    _atomic_write_bytes,
    _prune_cache_dir,
    get_storage_service,
)

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/resources", tags=["Student Resources"])

_STAFF_ROLES = {"ROOT_ADMIN", "INSTITUTE_DIRECTOR", "BRANCH_MANAGER", "TEACHER"}
_PAGE_CACHE_MAX_BYTES = 150 * 1024 * 1024
_PAGE_CACHE_TARGET_BYTES = 80 * 1024 * 1024


def _sanitize_download_name(raw_name: Optional[str], doc_id: str) -> str:
    base = Path(raw_name or f"{doc_id}.pdf").name
    cleaned = re.sub(r'["\\\r\n/]+', "_", base).strip()
    return cleaned or f"{doc_id}.pdf"


def _resolve_caller_scope(
    db: Session,
    current_user: Dict[str, Any],
    institute_id_param: Optional[str] = None,
) -> Tuple[Optional[str], List[Optional[str]], List[Optional[str]], bool]:
    """Return `(institute_id, allowed_branch_ids, allowed_batch_ids, is_staff)`.

    For `STUDENT`, lists hold their single branch/batch.
    For `PARENT`, lists hold the union of their active linked children's branches/batches.
    """
    role = current_user.get("role")
    uid = current_user.get("sub") or current_user.get("user_id") or current_user.get("id")
    jwt_inst = current_user.get("institute_id")
    jwt_branch = current_user.get("branch_id")

    if role == "ROOT_ADMIN":
        return institute_id_param, [], [], True
    if role == "INSTITUTE_DIRECTOR":
        if not jwt_inst:
            raise HTTPException(status_code=403, detail="Institute scope required.")
        return jwt_inst, [], [], True
    if role in ("BRANCH_MANAGER", "TEACHER"):
        if not jwt_inst:
            raise HTTPException(status_code=403, detail="Institute scope required.")
        return jwt_inst, ([jwt_branch] if jwt_branch else []), [], True

    if role == "STUDENT":
        stu = db.scalar(select(Student).where(Student.user_id == uid).limit(1))
        batch_id = stu.batch_id if stu else None
        branch_id = jwt_branch
        inst_id = jwt_inst
        if batch_id:
            row = db.execute(
                select(Batch.branch_id, Branch.institute_id)
                .join(Branch, Branch.id == Batch.branch_id)
                .where(Batch.id == batch_id)
                .limit(1)
            ).first()
            if row:
                branch_id = branch_id or row[0]
                inst_id = inst_id or row[1]
        if not inst_id:
            raise HTTPException(status_code=403, detail="Institute scope required.")
        return inst_id, ([branch_id] if branch_id else []), ([batch_id] if batch_id else []), False

    if role == "PARENT":
        stu_rows = db.execute(
            select(Student.batch_id, Batch.branch_id, Branch.institute_id)
            .join(ParentStudent, ParentStudent.student_id == Student.id)
            .join(Batch, Batch.id == Student.batch_id)
            .join(Branch, Branch.id == Batch.branch_id)
            .where(ParentStudent.parent_user_id == uid, ParentStudent.is_active == 1)
        ).all()
        batch_ids = list({r[0] for r in stu_rows if r[0]})
        branch_ids = list({r[1] for r in stu_rows if r[1]})
        inst_id = jwt_inst or (stu_rows[0][2] if stu_rows else None)
        if not inst_id:
            raise HTTPException(status_code=403, detail="Institute scope required.")
        return inst_id, branch_ids, batch_ids, False

    raise HTTPException(status_code=403, detail="Access denied.")


def _authorize_resource_read(
    db: Session,
    doc_id: str,
    current_user: Dict[str, Any],
    *,
    institute_id_param: Optional[str] = None,
) -> Tuple[KbDocument, bool]:
    doc = db.scalar(select(KbDocument).where(KbDocument.id == doc_id))
    if not doc or not doc.storage_key:
        raise HTTPException(status_code=404, detail="Resource not found.")

    role = current_user.get("role")
    inst_id, branch_ids, batch_ids, is_staff = _resolve_caller_scope(
        db, current_user, institute_id_param
    )

    if role != "ROOT_ADMIN":
        if not inst_id or not get_institute_settings(inst_id, db=db).kb_enabled:
            raise HTTPException(
                status_code=403,
                detail="Knowledge Base & Resources are disabled for this institute.",
            )

    if role == "ROOT_ADMIN":
        return doc, True

    if doc.visibility == "GLOBAL":
        if is_staff:
            return doc, True
        raise HTTPException(status_code=403, detail="Access denied.")

    if doc.visibility == "INSTITUTE":
        if doc.institute_id != inst_id:
            raise HTTPException(status_code=403, detail="Access denied.")
        if is_staff:
            if role in ("BRANCH_MANAGER", "TEACHER") and doc.branch_id:
                if doc.branch_id not in branch_ids:
                    raise HTTPException(status_code=403, detail="Access denied.")
            return doc, True

        if not getattr(doc, "is_student_visible", 0):
            raise HTTPException(status_code=403, detail="Resource is not published to students.")
        if doc.branch_id and doc.branch_id not in branch_ids:
            raise HTTPException(status_code=403, detail="Resource is scoped to another branch.")
        if doc.batch_id and doc.batch_id not in batch_ids:
            raise HTTPException(status_code=403, detail="Resource is scoped to another batch.")
        return doc, False

    if doc.visibility == "LIBRARY":
        grant = db.scalar(
            select(KbDocumentInstitute).where(
                KbDocumentInstitute.document_id == doc.id,
                KbDocumentInstitute.institute_id == inst_id,
            )
        )
        if not grant:
            raise HTTPException(status_code=403, detail="Resource is not assigned to your institute.")
        if is_staff:
            return doc, True
        if not getattr(grant, "is_student_visible", 0):
            raise HTTPException(status_code=403, detail="Resource is not published to students.")
        return doc, False

    raise HTTPException(status_code=403, detail="Access denied.")


@router.get("")
def list_student_resources(
    subject: Optional[str] = Query(None),
    doc_type: Optional[str] = Query(None),
    q: Optional[str] = Query(None),
    institute_id: Optional[str] = Query(None),
    current_user: Dict[str, Any] = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> List[Dict[str, Any]]:
    role = current_user.get("role")
    inst_id, branch_ids, batch_ids, is_staff = _resolve_caller_scope(
        db, current_user, institute_id
    )

    if role != "ROOT_ADMIN":
        if not inst_id or not get_institute_settings(inst_id, db=db).kb_enabled:
            return []

    if role == "ROOT_ADMIN" and not inst_id:
        stmt = (
            select(KbDocument)
            .where(KbDocument.storage_key.isnot(None), KbDocument.visibility != "GLOBAL")
            .order_by(KbDocument.created_at.desc())
        )
    else:
        inst_clause = and_(
            KbDocument.visibility == "INSTITUTE",
            KbDocument.institute_id == inst_id,
        )
        if not is_staff:
            inst_clause = and_(inst_clause, KbDocument.is_student_visible == 1)
            if branch_ids:
                inst_clause = and_(
                    inst_clause,
                    or_(KbDocument.branch_id.is_(None), KbDocument.branch_id.in_(branch_ids)),
                )
            else:
                inst_clause = and_(inst_clause, KbDocument.branch_id.is_(None))
            if batch_ids:
                inst_clause = and_(
                    inst_clause,
                    or_(KbDocument.batch_id.is_(None), KbDocument.batch_id.in_(batch_ids)),
                )
            else:
                inst_clause = and_(inst_clause, KbDocument.batch_id.is_(None))
        elif role in ("BRANCH_MANAGER", "TEACHER") and branch_ids:
            inst_clause = and_(
                inst_clause,
                or_(KbDocument.branch_id.is_(None), KbDocument.branch_id.in_(branch_ids)),
            )

        grant_conds = [
            KbDocumentInstitute.document_id == KbDocument.id,
            KbDocumentInstitute.institute_id == inst_id,
        ]
        if not is_staff:
            grant_conds.append(KbDocumentInstitute.is_student_visible == 1)
        lib_clause = and_(
            KbDocument.visibility == "LIBRARY",
            exists(select(KbDocumentInstitute.document_id).where(*grant_conds)),
        )

        stmt = (
            select(KbDocument)
            .where(
                KbDocument.storage_key.isnot(None),
                KbDocument.status == "READY",
                or_(inst_clause, lib_clause),
            )
            .order_by(KbDocument.created_at.desc())
        )

    if doc_type and doc_type.strip().upper() != "ALL":
        stmt = stmt.where(KbDocument.doc_type == doc_type.strip().upper())

    docs = list(db.scalars(stmt.limit(300)).all())

    subj_clean = (subject or "").strip().lower()
    q_clean = (q or "").strip().lower()
    out: List[Dict[str, Any]] = []
    for doc in docs:
        if subj_clean and subj_clean != "all":
            if (doc.subject or "").strip().lower() != subj_clean:
                continue
        if q_clean:
            hay = " ".join(
                [doc.title or "", doc.description or "", doc.subject or "", doc.doc_type or ""]
            ).lower()
            if q_clean not in hay:
                continue
        ext = Path(doc.file_name or doc.storage_key or "").suffix.lower().lstrip(".") or "pdf"
        out.append(
            {
                "id": doc.id,
                "title": doc.title,
                "description": doc.description,
                "doc_type": doc.doc_type,
                "subject": doc.subject,
                "visibility": doc.visibility,
                "file_name": doc.file_name,
                "file_ext": ext,
                "file_size_bytes": int(doc.file_size_bytes or 0),
                "page_count": doc.page_count,
                "allow_download": bool(getattr(doc, "allow_download", 1)),
                "batch_id": doc.batch_id,
                "created_at": doc.created_at,
            }
        )
    return out


@router.get("/{doc_id}/file")
def get_resource_file(
    doc_id: str,
    format: Optional[str] = Query(None),
    download: bool = Query(False),
    institute_id: Optional[str] = Query(None),
    current_user: Dict[str, Any] = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    doc, is_staff = _authorize_resource_read(
        db, doc_id, current_user, institute_id_param=institute_id
    )
    if download and not is_staff and not getattr(doc, "allow_download", 1):
        raise HTTPException(
            status_code=403,
            detail="Downloads are disabled for this resource.",
        )

    storage = get_storage_service()
    dl_name = _sanitize_download_name(doc.file_name, doc.id)
    ext = Path(dl_name).suffix.lower()
    presigned = storage.generate_presigned_download_url(
        doc.storage_key,  # type: ignore[arg-type]
        expires_in=900,
        filename=dl_name,
        attachment=download,
    )
    allow_dl = bool(getattr(doc, "allow_download", 1) or is_staff)

    if presigned and (presigned.startswith("http://") or presigned.startswith("https://")):
        if format == "json":
            return {
                "url": presigned,
                "direct": True,
                "file_name": dl_name,
                "allow_download": allow_dl,
            }
        return RedirectResponse(url=presigned, status_code=307)

    if format == "json":
        return {
            "url": None,
            "direct": False,
            "file_name": dl_name,
            "allow_download": allow_dl,
        }

    local_path = storage.get_local_path_or_download(doc.storage_key)  # type: ignore[arg-type]
    if not local_path or not local_path.exists():
        raise HTTPException(status_code=404, detail="Resource file not found in storage.")

    disp = "attachment" if download else "inline"
    return FileResponse(
        str(local_path),
        media_type=CONTENT_TYPES_BY_EXT.get(ext, "application/octet-stream"),
        headers={
            "Content-Disposition": f'{disp}; filename="{dl_name}"',
            "Cache-Control": "private, max-age=300",
        },
    )


@router.get("/{doc_id}/page/{page_number}")
def get_resource_single_page(
    doc_id: str,
    page_number: int,
    institute_id: Optional[str] = Query(None),
    current_user: Dict[str, Any] = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if page_number < 1:
        raise HTTPException(status_code=400, detail="Page number must be >= 1.")

    doc, _is_staff = _authorize_resource_read(
        db, doc_id, current_user, institute_id_param=institute_id
    )
    ext = Path(doc.file_name or doc.storage_key or "").suffix.lower()
    if ext != ".pdf":
        raise HTTPException(
            status_code=400,
            detail="Single-page preview is only supported for PDF resources.",
        )

    hash8 = (doc.content_hash or "v0")[:8]
    cache_dir = settings.DATA_DIR / "kb_page_cache"
    slice_path = cache_dir / f"{doc.id}_{hash8}_p{page_number}.pdf"
    total_pages: Optional[int] = doc.page_count

    if not slice_path.exists():
        storage = get_storage_service()
        src_path = storage.get_local_path_or_download(doc.storage_key)  # type: ignore[arg-type]
        if not src_path or not src_path.exists():
            raise HTTPException(status_code=404, detail="Source PDF not found in storage.")

        src = fitz.open(str(src_path))
        try:
            total_pages = int(len(src))
            if page_number > total_pages:
                raise HTTPException(
                    status_code=404,
                    detail=f"Page {page_number} is out of range (document has {total_pages} pages).",
                )
            out = fitz.open()
            try:
                out.insert_pdf(src, from_page=page_number - 1, to_page=page_number - 1)
                data = out.tobytes(deflate=True)
            finally:
                out.close()
        finally:
            src.close()

        _atomic_write_bytes(slice_path, data)
        _prune_cache_dir(
            cache_dir,
            max_bytes=_PAGE_CACHE_MAX_BYTES,
            target_bytes=_PAGE_CACHE_TARGET_BYTES,
        )

    headers = {
        "Content-Disposition": f'inline; filename="{doc.id}_p{page_number}.pdf"',
        "Cache-Control": "private, max-age=3600",
    }
    if total_pages is not None:
        headers["X-Total-Pages"] = str(total_pages)
    return FileResponse(str(slice_path), media_type="application/pdf", headers=headers)
