"""Knowledge Base admin routes (`/api/kb/*`).

Read-only document inventory for root admins, institute directors, and branch
managers. Ingestion remains a backend/offline job; these routes expose what is
available to the RAG assistant without leaking chunk text or answer keys.
"""

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.app.db.models import KbDocument
from backend.app.db.session import get_db
from backend.app.services.auth import require_branch_manager

router = APIRouter(prefix="/api/kb", tags=["Knowledge Base"])


def _doc_dict(doc: KbDocument) -> Dict[str, Any]:
    return {
        "id": doc.id,
        "institute_id": doc.institute_id,
        "branch_id": doc.branch_id,
        "title": doc.title,
        "doc_type": doc.doc_type,
        "subject": doc.subject,
        "source_key": doc.source_key,
        "chunk_count": doc.chunk_count,
        "created_at": doc.created_at,
    }


def _scoped_statement(current_user: Dict[str, Any], institute_id: Optional[str]):
    stmt = select(KbDocument).order_by(KbDocument.created_at.desc()).limit(200)
    role = current_user.get("role")
    if role == "ROOT_ADMIN":
        if institute_id:
            stmt = stmt.where(KbDocument.institute_id == institute_id)
        return stmt
    if role == "INSTITUTE_DIRECTOR":
        inst = current_user.get("institute_id")
        if not inst:
            raise HTTPException(status_code=403, detail="Institute scope required.")
        return stmt.where(KbDocument.institute_id == inst)
    if role == "BRANCH_MANAGER":
        inst = current_user.get("institute_id")
        branch = current_user.get("branch_id")
        if not inst:
            raise HTTPException(status_code=403, detail="Institute scope required.")
        stmt = stmt.where(KbDocument.institute_id == inst)
        if branch:
            stmt = stmt.where(
                (KbDocument.branch_id.is_(None)) | (KbDocument.branch_id == branch)
            )
        return stmt
    raise HTTPException(status_code=403, detail="Staff access required.")


@router.get("/documents")
def list_kb_documents(
    institute_id: Optional[str] = None,
    current_user: Dict[str, Any] = Depends(require_branch_manager),
    db: Session = Depends(get_db),
) -> List[Dict[str, Any]]:
    rows = db.scalars(_scoped_statement(current_user, institute_id)).all()
    return [_doc_dict(doc) for doc in rows]


@router.get("/status")
def get_kb_status(
    current_user: Dict[str, Any] = Depends(require_branch_manager),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    stmt = _scoped_statement(current_user, None)
    ids = list(db.scalars(stmt).all())
    total_chunks = int(
        db.scalar(
            select(func.coalesce(func.sum(KbDocument.chunk_count), 0)).where(
                KbDocument.id.in_([d.id for d in ids])
            )
        )
        or 0
    ) if ids else 0
    from backend.app.services.institute_settings_service import get_institute_settings

    inst_id = current_user.get("institute_id")
    return {
        "documents": len(ids),
        "chunks": total_chunks,
        "institute_id": inst_id,
        "kb_enabled": get_institute_settings(inst_id, db=db).kb_enabled,
    }
