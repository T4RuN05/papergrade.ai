"""Incremental Knowledge Base ingestion for PaperGrade AI (Phase 4 RAG).

Usage:
    PYTHONPATH=. python backend/scripts/ingest_kb.py [--institute-id inst_test_institute] [--dry-run]

- Parses `frontend/src/lib/helpDocsData.ts` as doc_type="POLICY".
- Parses `resources/*.pdf` via PyMuPDF (`fitz`) as doc_type="TEXTBOOK".
- Uses SHA-256 in `source_key` so unchanged files are skipped (0 API calls),
  and updated files replace only their own `KbDocument` + cascaded `KbChunk` rows.
"""

from __future__ import annotations

import argparse
import re
import uuid
from pathlib import Path
from typing import List, Optional, Tuple

from sqlalchemy import delete, select

from backend.app.db.base import get_iso_now
from backend.app.db.models import KbChunk, KbDocument, KbDocumentInstitute
from backend.app.db.session import get_session
from backend.app.services.kb_ingestion_service import (
    chunk_text as _chunk_text,
    embed_document_chunks,
    extract_text_and_pages,
    sha256_hex as _sha256_bytes,
)

ROOT_DIR = Path(__file__).resolve().parents[2]
RESOURCES_DIR = ROOT_DIR / "resources"
HELP_DOCS_PATH = ROOT_DIR / "frontend" / "src" / "lib" / "helpDocsData.ts"


def _extract_pdf_chunks(pdf_path: Path) -> Tuple[List[str], Optional[int]]:
    text, page_count = extract_text_and_pages(pdf_path.read_bytes(), pdf_path.name)
    return _chunk_text(text), page_count


def _extract_help_docs_chunks(ts_path: Path) -> List[str]:
    raw = ts_path.read_text(encoding="utf-8", errors="ignore")
    strings = re.findall(r'"([^"\\]{12,})"', raw)
    return _chunk_text("\n".join(strings), chunk_size=1000, overlap=100)


def _ingest_one(
    *,
    institute_id: Optional[str],
    visibility: str,
    title: str,
    doc_type: str,
    subject: Optional[str],
    rel_key: str,
    file_name: Optional[str],
    file_size_bytes: int,
    page_count: Optional[int],
    content_hash: str,
    chunks: List[str],
    embed: bool,
    dry_run: bool,
) -> Tuple[str, int]:
    source_key = f"{rel_key}:{content_hash[:16]}"
    eff_inst_id = institute_id if visibility == "INSTITUTE" else None

    # Short read session to check unchanged skip without holding a connection during embeddings.
    with get_session() as db:
        q = select(KbDocument).where(
            KbDocument.title == title,
            KbDocument.visibility == visibility,
        )
        if eff_inst_id is not None:
            q = q.where(KbDocument.institute_id == eff_inst_id)
        else:
            q = q.where(KbDocument.institute_id.is_(None))
        existing = db.scalar(q)
        if existing and existing.source_key == source_key:
            return "SKIPPED", existing.chunk_count

    if dry_run:
        return "DRY_RUN", len(chunks)

    # Zero-hold embedding outside DB session.
    vectors = embed_document_chunks(chunks) if embed else [None] * len(chunks)

    with get_session() as db:
        q = select(KbDocument).where(
            KbDocument.title == title,
            KbDocument.visibility == visibility,
        )
        if eff_inst_id is not None:
            q = q.where(KbDocument.institute_id == eff_inst_id)
        else:
            q = q.where(KbDocument.institute_id.is_(None))
        existing = db.scalar(q)
        if existing and existing.source_key == source_key:
            return "SKIPPED", existing.chunk_count

        preserved_grants: List[Tuple[str, Optional[str], str]] = []
        if existing:
            if visibility == "LIBRARY":
                preserved_grants = [
                    (g.institute_id, g.granted_by, g.created_at)
                    for g in db.scalars(
                        select(KbDocumentInstitute).where(
                            KbDocumentInstitute.document_id == existing.id
                        )
                    ).all()
                ]
            db.execute(delete(KbChunk).where(KbChunk.document_id == existing.id))
            db.execute(
                delete(KbDocumentInstitute).where(
                    KbDocumentInstitute.document_id == existing.id
                )
            )
            db.delete(existing)
            db.flush()

        doc_id = f"kbd_{uuid.uuid4().hex[:12]}"
        now = get_iso_now()
        doc_row = KbDocument(
            id=doc_id,
            institute_id=eff_inst_id,
            branch_id=None,
            title=title,
            doc_type=doc_type,
            subject=subject,
            source_key=source_key,
            visibility=visibility,
            status="READY",
            content_hash=content_hash,
            file_name=file_name,
            file_size_bytes=file_size_bytes,
            page_count=page_count,
            chunk_count=len(chunks),
            created_at=now,
            updated_at=now,
        )
        db.add(doc_row)
        db.flush()

        for g_inst, g_by, g_at in preserved_grants:
            db.add(
                KbDocumentInstitute(
                    document_id=doc_id,
                    institute_id=g_inst,
                    granted_by=g_by,
                    created_at=g_at,
                )
            )

        for idx, (txt, vec) in enumerate(zip(chunks, vectors)):
            db.add(
                KbChunk(
                    id=f"kbc_{uuid.uuid4().hex[:12]}",
                    document_id=doc_id,
                    institute_id=eff_inst_id,
                    chunk_index=idx,
                    content=txt,
                    embedding=vec,
                    created_at=now,
                )
            )
        db.commit()
    return "INGESTED", len(chunks)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--institute-id", default=None)
    parser.add_argument("--visibility", choices=("GLOBAL", "LIBRARY", "INSTITUTE"), default=None)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    if HELP_DOCS_PATH.exists():
        h_bytes = HELP_DOCS_PATH.read_bytes()
        h_chunks = _extract_help_docs_chunks(HELP_DOCS_PATH)
        status, cnt = _ingest_one(
            institute_id=None,
            visibility="GLOBAL",
            title="PaperGrade Platform Manual & Policies",
            doc_type="POLICY",
            subject=None,
            rel_key="frontend/src/lib/helpDocsData.ts",
            file_name=HELP_DOCS_PATH.name,
            file_size_bytes=len(h_bytes),
            page_count=None,
            content_hash=_sha256_bytes(h_bytes),
            chunks=h_chunks,
            embed=not args.dry_run,
            dry_run=args.dry_run,
        )
        print(f"[POLICY/GLOBAL] helpDocsData.ts -> {status} ({cnt} chunks)")

    if RESOURCES_DIR.exists():
        vis = args.visibility or "LIBRARY"
        for pdf in sorted(RESOURCES_DIR.glob("*.pdf")):
            p_bytes = pdf.read_bytes()
            p_chunks, p_pages = _extract_pdf_chunks(pdf)
            subj = pdf.stem.split()[0]
            status, cnt = _ingest_one(
                institute_id=args.institute_id,
                visibility=vis,
                title=pdf.stem,
                doc_type="TEXTBOOK",
                subject=subj,
                rel_key=f"resources/{pdf.name}",
                file_name=pdf.name,
                file_size_bytes=len(p_bytes),
                page_count=p_pages,
                content_hash=_sha256_bytes(p_bytes),
                chunks=p_chunks,
                embed=not args.dry_run,
                dry_run=args.dry_run,
            )
            print(f"[TEXTBOOK/{vis}] {pdf.name} -> {status} ({cnt} chunks)")


if __name__ == "__main__":
    main()
