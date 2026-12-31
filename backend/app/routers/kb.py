"""Knowledge Base admin & retrieval routes (`/api/kb/*`).

- Read-only inventory (`GET /documents`, `GET /status`): ROOT_ADMIN, INSTITUTE_DIRECTOR, BRANCH_MANAGER.
- All mutations, R2 downloads, library grants, re-embedding & search preview: ROOT_ADMIN only.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

import fitz
from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Response, UploadFile, status
from fastapi.responses import FileResponse, RedirectResponse
from pydantic import BaseModel
from sqlalchemy import and_, delete, exists, func, or_, select
from sqlalchemy.orm import Session

from backend.app.chat.vector_store import embed_query, search_kb
from backend.app.db.base import get_iso_now
from backend.app.db.models import AuditLog, Batch, Branch, Institute, KbChunk, KbDocument, KbDocumentInstitute, KbFigure
from backend.app.db.session import get_db
from backend.app.services.auth import require_branch_manager, require_root_admin
from backend.app.services.institute_settings_service import get_institute_settings
from backend.app.services.kb_figures_extractor import build_kb_figure_prefix
from backend.app.services.kb_ingestion_service import (
    ALLOWED_KB_DOC_TYPES,
    ALLOWED_KB_EXTENSIONS,
    ALLOWED_KB_VISIBILITIES,
    CONTENT_TYPES_BY_EXT,
    MIN_EXTRACTABLE_CHARS,
    build_kb_storage_key,
    enqueue_kb_ingestion,
    extract_text_and_pages,
    sha256_hex,
)
from backend.app.services.storage import get_storage_service

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/kb", tags=["Knowledge Base"])

MAX_SHARED_LIBRARY_FILE_MB = 50


class KbGrantRequest(BaseModel):
    institute_id: str
    is_student_visible: bool = False


class KbGrantUpdateRequest(BaseModel):
    is_student_visible: bool


class KbDocumentUpdateRequest(BaseModel):
    title: Optional[str] = None
    subject: Optional[str] = None
    description: Optional[str] = None
    is_student_visible: Optional[bool] = None
    allow_download: Optional[bool] = None
    enable_embeddings: Optional[bool] = None
    batch_id: Optional[str] = None


class KbSearchPreviewRequest(BaseModel):
    query: str
    institute_id: str
    branch_id: Optional[str] = None


def _doc_dict(
    doc: KbDocument,
    *,
    can_manage: bool,
    granted_ids: Optional[List[str]] = None,
    target_institute_id: Optional[str] = None,
    grant_student_visible: Optional[bool] = None,
) -> Dict[str, Any]:
    g_ids = granted_ids if granted_ids is not None else []
    is_granted = (
        (target_institute_id in g_ids)
        if (doc.visibility == "LIBRARY" and target_institute_id)
        else (doc.visibility in ("GLOBAL", "INSTITUTE"))
    )
    eff_grant_vis = (
        bool(grant_student_visible)
        if grant_student_visible is not None
        else bool(getattr(doc, "is_student_visible", 0))
    )
    return {
        "id": doc.id,
        "institute_id": doc.institute_id,
        "branch_id": doc.branch_id,
        "batch_id": getattr(doc, "batch_id", None),
        "title": doc.title,
        "doc_type": doc.doc_type,
        "subject": doc.subject,
        "description": getattr(doc, "description", None),
        "source_key": doc.source_key,
        "visibility": doc.visibility,
        "status": doc.status,
        "error_message": doc.error_message,
        "file_name": doc.file_name,
        "file_size_bytes": int(doc.file_size_bytes or 0),
        "page_count": doc.page_count,
        "has_source_file": bool(doc.storage_key),
        "chunk_count": int(doc.chunk_count or 0),
        "figure_count": int(getattr(doc, "figure_count", 0) or 0),
        "is_student_visible": bool(getattr(doc, "is_student_visible", 0)),
        "enable_embeddings": bool(getattr(doc, "enable_embeddings", 1)),
        "allow_download": bool(getattr(doc, "allow_download", 1)),
        "grant_student_visible": eff_grant_vis,
        "created_at": doc.created_at,
        "updated_at": doc.updated_at,
        "granted_institute_ids": g_ids if can_manage else [],
        "is_granted_to_selected": is_granted,
        "can_manage": can_manage,
    }


def _resolve_read_scope(
    current_user: Dict[str, Any],
    institute_id: Optional[str],
) -> tuple[Optional[str], Optional[str], bool]:
    role = current_user.get("role")
    if role == "ROOT_ADMIN":
        return institute_id, None, True
    if role == "INSTITUTE_DIRECTOR":
        inst = current_user.get("institute_id")
        if not inst:
            raise HTTPException(status_code=403, detail="Institute scope required.")
        return inst, None, False
    if role == "BRANCH_MANAGER":
        inst = current_user.get("institute_id")
        if not inst:
            raise HTTPException(status_code=403, detail="Institute scope required.")
        return inst, current_user.get("branch_id"), False
    raise HTTPException(status_code=403, detail="Staff access required.")


def _fetch_scoped_docs(
    db: Session,
    *,
    inst_id: Optional[str],
    branch_id: Optional[str],
    is_root: bool,
    include_unassigned_library: bool = False,
    limit: Optional[int] = 300,
) -> List[KbDocument]:
    stmt = select(KbDocument).order_by(KbDocument.created_at.desc())
    if limit is not None:
        stmt = stmt.limit(limit)
    if is_root and not inst_id:
        return list(db.scalars(stmt).all())

    if is_root and include_unassigned_library:
        inst_clause = and_(
            KbDocument.visibility == "INSTITUTE",
            KbDocument.institute_id == inst_id,
        )
        stmt = stmt.where(
            or_(
                KbDocument.visibility == "GLOBAL",
                KbDocument.visibility == "LIBRARY",
                inst_clause,
            )
        )
        return list(db.scalars(stmt).all())

    inst_clause = and_(
        KbDocument.visibility == "INSTITUTE",
        KbDocument.institute_id == inst_id,
    )
    if branch_id:
        inst_clause = and_(
            inst_clause,
            or_(KbDocument.branch_id.is_(None), KbDocument.branch_id == branch_id),
        )
    lib_clause = and_(
        KbDocument.visibility == "LIBRARY",
        exists(
            select(KbDocumentInstitute.document_id).where(
                KbDocumentInstitute.document_id == KbDocument.id,
                KbDocumentInstitute.institute_id == inst_id,
            )
        ),
    )
    stmt = stmt.where(or_(KbDocument.visibility == "GLOBAL", inst_clause, lib_clause))
    return list(db.scalars(stmt).all())


def _load_grants_and_visibility(
    db: Session, doc_ids: List[str]
) -> tuple[Dict[str, List[str]], Dict[str, Dict[str, bool]]]:
    if not doc_ids:
        return {}, {}
    out_ids: Dict[str, List[str]] = {}
    out_vis: Dict[str, Dict[str, bool]] = {}
    for did, iid, is_vis in db.execute(
        select(
            KbDocumentInstitute.document_id,
            KbDocumentInstitute.institute_id,
            KbDocumentInstitute.is_student_visible,
        ).where(KbDocumentInstitute.document_id.in_(doc_ids))
    ).all():
        out_ids.setdefault(did, []).append(iid)
        out_vis.setdefault(did, {})[iid] = bool(is_vis)
    return out_ids, out_vis


def _load_grants_map(db: Session, doc_ids: List[str]) -> Dict[str, List[str]]:
    out_ids, _ = _load_grants_and_visibility(db, doc_ids)
    return out_ids


@router.get("/documents")
def list_kb_documents(
    institute_id: Optional[str] = None,
    include_unassigned_library: bool = Query(False),
    current_user: Dict[str, Any] = Depends(require_branch_manager),
    db: Session = Depends(get_db),
) -> List[Dict[str, Any]]:
    inst_id, branch_id, is_root = _resolve_read_scope(current_user, institute_id)
    docs = _fetch_scoped_docs(
        db,
        inst_id=inst_id,
        branch_id=branch_id,
        is_root=is_root,
        include_unassigned_library=bool(is_root and include_unassigned_library),
    )
    lib_ids = [d.id for d in docs if d.visibility == "LIBRARY"]
    grants_map, grant_vis_map = (
        _load_grants_and_visibility(db, lib_ids)
        if (is_root or inst_id)
        else ({}, {})
    )
    return [
        _doc_dict(
            doc,
            can_manage=is_root,
            granted_ids=grants_map.get(doc.id, []),
            target_institute_id=inst_id,
            grant_student_visible=(
                grant_vis_map.get(doc.id, {}).get(inst_id, False)
                if (doc.visibility == "LIBRARY" and inst_id)
                else None
            ),
        )
        for doc in docs
    ]


@router.get("/status")
def get_kb_status(
    institute_id: Optional[str] = None,
    current_user: Dict[str, Any] = Depends(require_branch_manager),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    inst_id, branch_id, is_root = _resolve_read_scope(current_user, institute_id)
    docs = _fetch_scoped_docs(
        db,
        inst_id=inst_id,
        branch_id=branch_id,
        is_root=is_root,
        include_unassigned_library=False,
        limit=None,
    )
    inst_docs = [d for d in docs if d.visibility == "INSTITUTE"]
    lib_docs = [d for d in docs if d.visibility == "LIBRARY"]
    global_docs = [d for d in docs if d.visibility == "GLOBAL"]
    processing_count = sum(1 for d in docs if d.status == "PROCESSING")
    total_chunks = sum(int(d.chunk_count or 0) for d in docs)
    cfg = get_institute_settings(inst_id, db=db)
    return {
        "documents": len(docs),
        "institute_documents": len(inst_docs),
        "granted_library_documents": len(lib_docs),
        "global_documents": len(global_docs),
        "chunks": total_chunks,
        "processing_count": processing_count,
        "institute_id": inst_id,
        "kb_enabled": cfg.kb_enabled,
        "kb_max_documents": cfg.kb_max_documents,
        "kb_max_file_size_mb": cfg.kb_max_file_size_mb,
    }


@router.post("/documents", status_code=status.HTTP_202_ACCEPTED)
async def upload_kb_document(
    file: UploadFile = File(...),
    title: str = Form(...),
    doc_type: str = Form(...),
    subject: Optional[str] = Form(None),
    visibility: str = Form("INSTITUTE"),
    institute_id: Optional[str] = Form(None),
    branch_id: Optional[str] = Form(None),
    batch_id: Optional[str] = Form(None),
    description: Optional[str] = Form(None),
    is_student_visible: bool = Form(False),
    enable_embeddings: bool = Form(True),
    allow_download: bool = Form(True),
    replace_existing: bool = Form(False),
    grant_institute_id: Optional[str] = Form(None),
    current_user: Dict[str, Any] = Depends(require_root_admin),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    clean_title = (title or "").strip()
    clean_type = (doc_type or "").strip().upper()
    clean_vis = (visibility or "INSTITUTE").strip().upper()
    clean_subject = (subject or "").strip() or None
    clean_description = (description or "").strip()[:500] or None
    file_name = (file.filename or "document.pdf").strip()
    ext = Path(file_name).suffix.lower()

    if not clean_title:
        raise HTTPException(status_code=400, detail="Document title is required.")
    if clean_type not in ALLOWED_KB_DOC_TYPES:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid doc_type. Allowed: {', '.join(sorted(ALLOWED_KB_DOC_TYPES))}.",
        )
    if clean_vis not in ALLOWED_KB_VISIBILITIES:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid visibility. Allowed: {', '.join(sorted(ALLOWED_KB_VISIBILITIES))}.",
        )
    if clean_vis == "GLOBAL" and clean_type != "POLICY":
        raise HTTPException(
            status_code=400,
            detail="Only PaperGrade AI POLICY documents can have GLOBAL visibility. Use LIBRARY for shared curriculum.",
        )
    if clean_vis == "GLOBAL" and (not enable_embeddings or is_student_visible):
        raise HTTPException(
            status_code=400,
            detail="GLOBAL policy documents must remain Mark AI embeddings-only.",
        )
    if not enable_embeddings and not is_student_visible:
        raise HTTPException(
            status_code=400,
            detail="Enable either Mark AI embeddings or Student Resources visibility.",
        )
    if ext not in ALLOWED_KB_EXTENSIONS:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported file type '{ext}'. Allowed: .pdf, .docx, .txt, .md.",
        )

    eff_inst_id: Optional[str] = None
    eff_branch_id: Optional[str] = None
    eff_batch_id: Optional[str] = None
    max_mb = MAX_SHARED_LIBRARY_FILE_MB

    if clean_vis == "INSTITUTE":
        eff_inst_id = (institute_id or "").strip() or None
        if not eff_inst_id:
            raise HTTPException(
                status_code=400, detail="institute_id is required for INSTITUTE-private documents."
            )
        inst_row = db.scalar(select(Institute).where(Institute.id == eff_inst_id))
        if not inst_row or getattr(inst_row, "is_deleted", 0) == 1:
            raise HTTPException(status_code=404, detail="Institute not found.")
        cfg = get_institute_settings(eff_inst_id, db=db)
        if not cfg.kb_enabled:
            raise HTTPException(
                status_code=403,
                detail="Knowledge Base is currently disabled for this institute.",
            )
        max_mb = int(cfg.kb_max_file_size_mb)
        eff_branch_id = (branch_id or "").strip() or None
        if eff_branch_id:
            branch_row = db.scalar(
                select(Branch).where(
                    Branch.id == eff_branch_id,
                    Branch.institute_id == eff_inst_id,
                )
            )
            if not branch_row or getattr(branch_row, "is_deleted", 0) == 1:
                raise HTTPException(
                    status_code=404, detail="Branch not found for this institute."
                )
        eff_batch_id = (batch_id or "").strip() or None
        if eff_batch_id:
            batch_row = db.execute(
                select(Batch.id, Batch.branch_id)
                .join(Branch, Branch.id == Batch.branch_id)
                .where(Batch.id == eff_batch_id, Branch.institute_id == eff_inst_id)
            ).first()
            if not batch_row:
                raise HTTPException(
                    status_code=404, detail="Batch not found for this institute."
                )
            if eff_branch_id and batch_row[1] != eff_branch_id:
                raise HTTPException(
                    status_code=404, detail="Batch does not belong to the selected branch."
                )
            if not eff_branch_id:
                eff_branch_id = batch_row[1]

    max_bytes = max_mb * 1024 * 1024
    chunks_buf = bytearray()
    while True:
        chunk = await file.read(1024 * 1024)
        if not chunk:
            break
        if len(chunks_buf) + len(chunk) > max_bytes:
            raise HTTPException(
                status_code=413,
                detail=f"File exceeds the {max_mb} MB limit.",
            )
        chunks_buf.extend(chunk)
    file_bytes = bytes(chunks_buf)
    if not file_bytes:
        raise HTTPException(status_code=400, detail="Uploaded file is empty.")

    # When embeddings are enabled, validate selectable text outside DB locks.
    # For Resources-Only uploads, skip text check so scanned PDFs/handouts are allowed.
    page_count: Optional[int] = None
    if enable_embeddings:
        try:
            extracted_text, page_count = await asyncio.to_thread(
                extract_text_and_pages, file_bytes, file_name
            )
        except Exception as exc:
            raise HTTPException(
                status_code=422, detail=f"Could not read document text: {exc}"
            )
        if len((extracted_text or "").strip()) < MIN_EXTRACTABLE_CHARS:
            raise HTTPException(
                status_code=422,
                detail=(
                    "Document contains insufficient selectable text (likely scanned/image-only). "
                    "Switch to 'Resources Only' or upload a text-selectable PDF, DOCX, TXT, or MD file."
                ),
            )
    elif ext == ".pdf":
        def _count_pdf_pages(raw: bytes) -> Optional[int]:
            try:
                with fitz.open(stream=raw, filetype="pdf") as pdf_doc:
                    return int(len(pdf_doc))
            except Exception:
                return None

        page_count = await asyncio.to_thread(_count_pdf_pages, file_bytes)

    content_hash = sha256_hex(file_bytes)

    dup_q = select(KbDocument).where(
        KbDocument.visibility == clean_vis,
        KbDocument.content_hash == content_hash,
    )
    if eff_inst_id is not None:
        dup_q = dup_q.where(KbDocument.institute_id == eff_inst_id)
    else:
        dup_q = dup_q.where(KbDocument.institute_id.is_(None))
    existing_dup = db.scalar(dup_q.limit(1))

    if existing_dup and not replace_existing:
        raise HTTPException(
            status_code=409,
            detail=f"An identical file is already uploaded as '{existing_dup.title}'. Enable replace to re-upload.",
        )

    old_storage_key_to_delete: Optional[str] = None
    old_fig_prefix_to_delete: Optional[str] = None
    preserved_grants: Dict[str, int] = {}
    if existing_dup and replace_existing:
        old_storage_key_to_delete = existing_dup.storage_key
        old_fig_prefix_to_delete = build_kb_figure_prefix(
            existing_dup.visibility, existing_dup.institute_id, existing_dup.id
        )
        if clean_vis == "LIBRARY":
            for gid, gvis in db.execute(
                select(
                    KbDocumentInstitute.institute_id,
                    KbDocumentInstitute.is_student_visible,
                ).where(KbDocumentInstitute.document_id == existing_dup.id)
            ).all():
                preserved_grants[gid] = int(gvis or 0)
        db.execute(delete(KbFigure).where(KbFigure.document_id == existing_dup.id))
        db.execute(delete(KbChunk).where(KbChunk.document_id == existing_dup.id))
        db.execute(
            delete(KbDocumentInstitute).where(
                KbDocumentInstitute.document_id == existing_dup.id
            )
        )
        db.delete(existing_dup)
        db.flush()
    elif clean_vis == "INSTITUTE" and eff_inst_id:
        cfg = get_institute_settings(eff_inst_id, db=db)
        cur_count = int(
            db.scalar(
                select(func.count(KbDocument.id)).where(
                    KbDocument.institute_id == eff_inst_id,
                    KbDocument.visibility == "INSTITUTE",
                )
            )
            or 0
        )
        if cur_count >= cfg.kb_max_documents:
            raise HTTPException(
                status_code=400,
                detail=(
                    f"Institute has reached its KB document limit ({cfg.kb_max_documents}). "
                    "Delete a document or raise the quota first."
                ),
            )

    doc_id = f"kbd_{uuid.uuid4().hex[:12]}"
    storage_key = build_kb_storage_key(clean_vis, eff_inst_id, doc_id, file_name)
    content_type = CONTENT_TYPES_BY_EXT.get(ext, "application/octet-stream")
    await asyncio.to_thread(
        get_storage_service().upload_file, file_bytes, storage_key, content_type
    )

    now = get_iso_now()
    caller_id = current_user.get("sub")
    doc_row = KbDocument(
        id=doc_id,
        institute_id=eff_inst_id,
        branch_id=eff_branch_id,
        batch_id=eff_batch_id,
        title=clean_title,
        doc_type=clean_type,
        subject=clean_subject,
        description=clean_description,
        source_key=f"upload/{file_name}:{content_hash[:16]}",
        visibility=clean_vis,
        is_student_visible=(1 if (is_student_visible and clean_vis == "INSTITUTE") else 0),
        enable_embeddings=(1 if enable_embeddings else 0),
        allow_download=(1 if allow_download else 0),
        status=("PROCESSING" if enable_embeddings else "READY"),
        error_message=None,
        content_hash=content_hash,
        file_name=file_name,
        file_size_bytes=len(file_bytes),
        page_count=page_count,
        storage_key=storage_key,
        uploaded_by=caller_id,
        chunk_count=0,
        created_at=now,
        updated_at=now,
    )
    db.add(doc_row)
    db.flush()

    granted_ids: List[str] = []
    target_grant_vis: Optional[bool] = None
    if clean_vis == "LIBRARY":
        clean_new_grant = (grant_institute_id or "").strip() or None
        if clean_new_grant and clean_new_grant not in preserved_grants:
            preserved_grants[clean_new_grant] = 1 if is_student_visible else 0
        for clean_grant_id, g_vis_val in preserved_grants.items():
            target_inst = db.scalar(select(Institute).where(Institute.id == clean_grant_id))
            if target_inst and getattr(target_inst, "is_deleted", 0) != 1:
                db.add(
                    KbDocumentInstitute(
                        document_id=doc_id,
                        institute_id=clean_grant_id,
                        granted_by=caller_id,
                        is_student_visible=int(g_vis_val or 0),
                        created_at=now,
                    )
                )
                granted_ids.append(clean_grant_id)
                if clean_new_grant and clean_grant_id == clean_new_grant:
                    target_grant_vis = bool(g_vis_val)

    db.add(
        AuditLog(
            id=f"aud_{uuid.uuid4().hex[:12]}",
            user_id=caller_id,
            action="UPLOAD_KB_DOCUMENT",
            resource_type="KB_DOCUMENT",
            resource_id=doc_id,
            details_json=json.dumps(
                {
                    "title": clean_title,
                    "doc_type": clean_type,
                    "visibility": clean_vis,
                    "institute_id": eff_inst_id,
                    "batch_id": eff_batch_id,
                    "is_student_visible": bool(is_student_visible),
                    "enable_embeddings": bool(enable_embeddings),
                    "allow_download": bool(allow_download),
                    "file_name": file_name,
                    "file_size_bytes": len(file_bytes),
                    "replace_existing": bool(replace_existing),
                    "granted_institute_ids": granted_ids,
                }
            ),
            created_at=now,
        )
    )
    db.commit()

    if old_storage_key_to_delete and old_storage_key_to_delete != storage_key:
        try:
            await asyncio.to_thread(
                get_storage_service().delete_file, old_storage_key_to_delete
            )
        except Exception:
            logger.warning("Could not delete replaced KB file %s", old_storage_key_to_delete)
    if old_fig_prefix_to_delete:
        try:
            await asyncio.to_thread(
                get_storage_service().delete_prefix, old_fig_prefix_to_delete
            )
        except Exception:
            logger.warning("Could not delete replaced KB figures prefix %s", old_fig_prefix_to_delete)

    if enable_embeddings:
        enqueue_kb_ingestion(doc_id, storage_key, file_bytes, file_name)
    return _doc_dict(
        doc_row,
        can_manage=True,
        granted_ids=granted_ids,
        target_institute_id=eff_inst_id or grant_institute_id,
        grant_student_visible=target_grant_vis,
    )


@router.patch("/documents/{doc_id}")
def update_kb_document(
    doc_id: str,
    req: KbDocumentUpdateRequest,
    current_user: Dict[str, Any] = Depends(require_root_admin),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    doc = db.scalar(select(KbDocument).where(KbDocument.id == doc_id))
    if not doc:
        raise HTTPException(status_code=404, detail="KB document not found.")

    if req.title is not None:
        clean_title = req.title.strip()
        if not clean_title:
            raise HTTPException(status_code=400, detail="Document title cannot be empty.")
        doc.title = clean_title
    if req.subject is not None:
        doc.subject = req.subject.strip() or None
    if req.description is not None:
        doc.description = req.description.strip()[:500] or None
    if req.allow_download is not None:
        doc.allow_download = 1 if req.allow_download else 0

    if req.batch_id is not None and doc.visibility == "INSTITUTE":
        clean_batch = req.batch_id.strip() or None
        if clean_batch:
            batch_row = db.execute(
                select(Batch.id, Batch.branch_id)
                .join(Branch, Branch.id == Batch.branch_id)
                .where(Batch.id == clean_batch, Branch.institute_id == doc.institute_id)
            ).first()
            if not batch_row:
                raise HTTPException(
                    status_code=404, detail="Batch not found for this institute."
                )
            doc.batch_id = clean_batch
            doc.branch_id = batch_row[1]
        else:
            doc.batch_id = None

    next_vis = (
        req.is_student_visible
        if req.is_student_visible is not None
        else bool(getattr(doc, "is_student_visible", 0))
    )
    next_embed = (
        req.enable_embeddings
        if req.enable_embeddings is not None
        else bool(getattr(doc, "enable_embeddings", 1))
    )

    if doc.visibility == "GLOBAL" and (next_vis or not next_embed):
        raise HTTPException(
            status_code=400,
            detail="GLOBAL policy documents must remain Mark AI embeddings-only.",
        )
    if doc.visibility == "INSTITUTE" and not next_vis and not next_embed:
        raise HTTPException(
            status_code=400,
            detail="At least one of Mark AI embeddings or Student Resources visibility must stay enabled.",
        )
    if doc.visibility == "INSTITUTE" and next_vis and not doc.storage_key:
        raise HTTPException(
            status_code=400,
            detail="Cannot expose a document without an archived source file.",
        )

    prev_embed = bool(getattr(doc, "enable_embeddings", 1))
    should_enqueue = False
    if req.enable_embeddings is not None and next_embed != prev_embed:
        if next_embed:
            if not doc.storage_key:
                raise HTTPException(
                    status_code=400,
                    detail="No archived source file exists for this document. Please re-upload it.",
                )
            raw_bytes = get_storage_service().download_file(doc.storage_key)
            extracted_text, _pages = extract_text_and_pages(raw_bytes, doc.file_name or doc.storage_key)
            if len((extracted_text or "").strip()) < MIN_EXTRACTABLE_CHARS:
                raise HTTPException(
                    status_code=422,
                    detail="Document lacks selectable text and cannot be indexed for Mark AI.",
                )
            doc.enable_embeddings = 1
            doc.status = "PROCESSING"
            doc.error_message = None
            should_enqueue = True
        else:
            db.execute(delete(KbChunk).where(KbChunk.document_id == doc.id))
            doc.enable_embeddings = 0
            doc.chunk_count = 0
            doc.status = "READY"
            doc.error_message = None

    if req.is_student_visible is not None and doc.visibility == "INSTITUTE":
        doc.is_student_visible = 1 if req.is_student_visible else 0

    now = get_iso_now()
    doc.updated_at = now
    db.add(
        AuditLog(
            id=f"aud_{uuid.uuid4().hex[:12]}",
            user_id=current_user.get("sub"),
            action="UPDATE_KB_DOCUMENT",
            resource_type="KB_DOCUMENT",
            resource_id=doc.id,
            details_json=json.dumps(req.model_dump(exclude_none=True)),
            created_at=now,
        )
    )
    db.commit()

    if should_enqueue and doc.storage_key:
        enqueue_kb_ingestion(doc.id, doc.storage_key, None, doc.file_name or "")

    grants_map = _load_grants_map(db, [doc.id]) if doc.visibility == "LIBRARY" else {}
    return _doc_dict(
        doc,
        can_manage=True,
        granted_ids=grants_map.get(doc.id, []),
    )


@router.post("/documents/{doc_id}/reembed", status_code=status.HTTP_202_ACCEPTED)
def reembed_kb_document(
    doc_id: str,
    current_user: Dict[str, Any] = Depends(require_root_admin),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    doc = db.scalar(select(KbDocument).where(KbDocument.id == doc_id))
    if not doc:
        raise HTTPException(status_code=404, detail="KB document not found.")
    if not doc.storage_key:
        raise HTTPException(
            status_code=400,
            detail="No archived source file exists for this document. Please re-upload it.",
        )
    if not getattr(doc, "enable_embeddings", 1):
        raise HTTPException(
            status_code=400,
            detail="Enable Mark AI embeddings for this document before re-embedding.",
        )
    if doc.status == "PROCESSING":
        raise HTTPException(
            status_code=409,
            detail="Document is already being indexed.",
        )

    now = get_iso_now()
    doc.status = "PROCESSING"
    doc.error_message = None
    doc.updated_at = now
    db.add(
        AuditLog(
            id=f"aud_{uuid.uuid4().hex[:12]}",
            user_id=current_user.get("sub"),
            action="REEMBED_KB_DOCUMENT",
            resource_type="KB_DOCUMENT",
            resource_id=doc.id,
            details_json=json.dumps({"title": doc.title, "storage_key": doc.storage_key}),
            created_at=now,
        )
    )
    db.commit()
    granted_ids = (
        _load_grants_map(db, [doc.id]).get(doc.id, [])
        if doc.visibility == "LIBRARY"
        else []
    )
    enqueue_kb_ingestion(doc.id, doc.storage_key, None, doc.file_name or "")
    return _doc_dict(doc, can_manage=True, granted_ids=granted_ids)


@router.get("/documents/{doc_id}/download")
def download_kb_document(
    doc_id: str,
    format: Optional[str] = Query(None),
    current_user: Dict[str, Any] = Depends(require_root_admin),
    db: Session = Depends(get_db),
):
    doc = db.scalar(select(KbDocument).where(KbDocument.id == doc_id))
    if not doc:
        raise HTTPException(status_code=404, detail="KB document not found.")
    if not doc.storage_key:
        raise HTTPException(status_code=404, detail="No archived source file for this document.")

    storage = get_storage_service()
    dl_name = re.sub(r'["\\\r\n/]+', "_", Path(doc.file_name or f"{doc.id}.pdf").name) or f"{doc.id}.pdf"
    ext = Path(dl_name).suffix.lower()
    presigned = storage.generate_presigned_download_url(
        doc.storage_key,
        expires_in=600,
        filename=dl_name,
        attachment=True,
    )
    if presigned and (presigned.startswith("http://") or presigned.startswith("https://")):
        if format == "json":
            return {"url": presigned, "direct": True, "file_name": dl_name}
        return RedirectResponse(url=presigned, status_code=307)

    if format == "json":
        return {"url": None, "direct": False, "file_name": dl_name}

    media_type = CONTENT_TYPES_BY_EXT.get(ext, "application/octet-stream")
    headers = {
        "Content-Disposition": f'attachment; filename="{dl_name}"',
        "Cache-Control": "private, no-cache",
    }
    local_path = storage.get_local_path_or_download(doc.storage_key)
    if local_path and local_path.exists():
        return FileResponse(str(local_path), media_type=media_type, headers=headers)

    raw_bytes = storage.download_file(doc.storage_key)
    return Response(content=raw_bytes, media_type=media_type, headers=headers)


@router.post("/documents/{doc_id}/grants")
def grant_library_document(
    doc_id: str,
    req: KbGrantRequest,
    current_user: Dict[str, Any] = Depends(require_root_admin),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    doc = db.scalar(select(KbDocument).where(KbDocument.id == doc_id))
    if not doc:
        raise HTTPException(status_code=404, detail="KB document not found.")
    if doc.visibility != "LIBRARY":
        raise HTTPException(
            status_code=400, detail="Only LIBRARY documents support per-institute grants."
        )
    target_inst = db.scalar(select(Institute).where(Institute.id == req.institute_id))
    if not target_inst or getattr(target_inst, "is_deleted", 0) == 1:
        raise HTTPException(status_code=404, detail="Institute not found.")

    existing = db.scalar(
        select(KbDocumentInstitute).where(
            KbDocumentInstitute.document_id == doc_id,
            KbDocumentInstitute.institute_id == req.institute_id,
        )
    )
    if not existing:
        now = get_iso_now()
        db.add(
            KbDocumentInstitute(
                document_id=doc_id,
                institute_id=req.institute_id,
                granted_by=current_user.get("sub"),
                is_student_visible=1 if req.is_student_visible else 0,
                created_at=now,
            )
        )
        db.add(
            AuditLog(
                id=f"aud_{uuid.uuid4().hex[:12]}",
                user_id=current_user.get("sub"),
                action="GRANT_KB_LIBRARY_DOCUMENT",
                resource_type="KB_DOCUMENT",
                resource_id=doc_id,
                details_json=json.dumps({"institute_id": req.institute_id, "title": doc.title}),
                created_at=now,
            )
        )
        db.commit()
    return {"status": "granted", "document_id": doc_id, "institute_id": req.institute_id}


@router.patch("/documents/{doc_id}/grants/{institute_id}")
def update_library_grant_visibility(
    doc_id: str,
    institute_id: str,
    req: KbGrantUpdateRequest,
    current_user: Dict[str, Any] = Depends(require_root_admin),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    doc = db.scalar(select(KbDocument).where(KbDocument.id == doc_id))
    if not doc:
        raise HTTPException(status_code=404, detail="KB document not found.")
    if doc.visibility != "LIBRARY":
        raise HTTPException(
            status_code=400, detail="Only LIBRARY documents support per-institute grants."
        )
    grant = db.scalar(
        select(KbDocumentInstitute).where(
            KbDocumentInstitute.document_id == doc_id,
            KbDocumentInstitute.institute_id == institute_id,
        )
    )
    if not grant:
        raise HTTPException(status_code=404, detail="Institute grant not found.")
    if req.is_student_visible and not doc.storage_key:
        raise HTTPException(
            status_code=400,
            detail="Cannot expose a library book without an archived PDF source file.",
        )

    grant.is_student_visible = 1 if req.is_student_visible else 0
    now = get_iso_now()
    db.add(
        AuditLog(
            id=f"aud_{uuid.uuid4().hex[:12]}",
            user_id=current_user.get("sub"),
            action="UPDATE_KB_GRANT_VISIBILITY",
            resource_type="KB_DOCUMENT",
            resource_id=doc_id,
            details_json=json.dumps(
                {
                    "institute_id": institute_id,
                    "title": doc.title,
                    "is_student_visible": bool(grant.is_student_visible),
                }
            ),
            created_at=now,
        )
    )
    db.commit()
    return {
        "status": "updated",
        "document_id": doc_id,
        "institute_id": institute_id,
        "is_student_visible": bool(grant.is_student_visible),
    }


@router.delete("/documents/{doc_id}/grants/{institute_id}")
def revoke_library_document(
    doc_id: str,
    institute_id: str,
    current_user: Dict[str, Any] = Depends(require_root_admin),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    doc = db.scalar(select(KbDocument).where(KbDocument.id == doc_id))
    if not doc:
        raise HTTPException(status_code=404, detail="KB document not found.")
    db.execute(
        delete(KbDocumentInstitute).where(
            KbDocumentInstitute.document_id == doc_id,
            KbDocumentInstitute.institute_id == institute_id,
        )
    )
    now = get_iso_now()
    db.add(
        AuditLog(
            id=f"aud_{uuid.uuid4().hex[:12]}",
            user_id=current_user.get("sub"),
            action="REVOKE_KB_LIBRARY_DOCUMENT",
            resource_type="KB_DOCUMENT",
            resource_id=doc_id,
            details_json=json.dumps({"institute_id": institute_id, "title": doc.title}),
            created_at=now,
        )
    )
    db.commit()
    return {"status": "revoked", "document_id": doc_id, "institute_id": institute_id}


@router.delete("/documents/{doc_id}")
def delete_kb_document(
    doc_id: str,
    current_user: Dict[str, Any] = Depends(require_root_admin),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    doc = db.scalar(select(KbDocument).where(KbDocument.id == doc_id))
    if not doc:
        raise HTTPException(status_code=404, detail="KB document not found.")

    storage_key = doc.storage_key
    fig_prefix = build_kb_figure_prefix(doc.visibility, doc.institute_id, doc_id)
    title = doc.title
    now = get_iso_now()
    db.add(
        AuditLog(
            id=f"aud_{uuid.uuid4().hex[:12]}",
            user_id=current_user.get("sub"),
            action="DELETE_KB_DOCUMENT",
            resource_type="KB_DOCUMENT",
            resource_id=doc_id,
            details_json=json.dumps(
                {
                    "title": title,
                    "visibility": doc.visibility,
                    "institute_id": doc.institute_id,
                }
            ),
            created_at=now,
        )
    )
    db.execute(delete(KbFigure).where(KbFigure.document_id == doc_id))
    db.execute(delete(KbChunk).where(KbChunk.document_id == doc_id))
    db.execute(delete(KbDocumentInstitute).where(KbDocumentInstitute.document_id == doc_id))
    db.delete(doc)
    db.commit()

    storage = get_storage_service()
    if storage_key:
        try:
            storage.delete_file(storage_key)
        except Exception as exc:
            logger.warning("Failed to delete KB source file %s: %s", storage_key, exc)
    try:
        storage.delete_prefix(fig_prefix)
    except Exception as exc:
        logger.warning("Failed to delete KB figures prefix %s: %s", fig_prefix, exc)

    return {"status": "deleted", "id": doc_id}


@router.post("/search-preview")
def preview_kb_search(
    req: KbSearchPreviewRequest,
    current_user: Dict[str, Any] = Depends(require_root_admin),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    clean_query = (req.query or "").strip()
    if not clean_query:
        raise HTTPException(status_code=400, detail="Search query is required.")
    inst = db.scalar(select(Institute).where(Institute.id == req.institute_id))
    if not inst or getattr(inst, "is_deleted", 0) == 1:
        raise HTTPException(status_code=404, detail="Institute not found.")

    try:
        qvec = embed_query(clean_query)
    except Exception as exc:
        logger.warning("KB search-preview embedding failed: %s", exc)
        raise HTTPException(
            status_code=503,
            detail="Embedding service temporarily unavailable. Please try again.",
        )
    if not qvec:
        raise HTTPException(
            status_code=503,
            detail="No embedding credentials configured.",
        )
    hits = search_kb(
        db,
        req.institute_id,
        qvec,
        top_k=4,
        query=clean_query,
        branch_id=req.branch_id,
        allow_all_institutes=False,
    )
    return {
        "query": clean_query,
        "institute_id": req.institute_id,
        "hits": hits,
    }
