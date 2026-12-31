"""Idempotent $0-embedding backfill uploading local HSC library PDFs to object storage (R2/local).

Usage:
    PYTHONPATH=. python backend/scripts/backfill_kb_sources_to_r2.py --dry-run
    PYTHONPATH=. python backend/scripts/backfill_kb_sources_to_r2.py [--enable-student-visible]

Matches existing `LIBRARY` rows in `kb_documents` by `title == pdf.stem` (case-insensitive fallback)
where `storage_key IS NULL`, uploads each PDF to `kb/library/{doc_id}/source.pdf`, and updates
`storage_key`, `file_name`, `file_size_bytes`, `page_count`, and `content_hash`.
Zero Gemini embedding calls are made.
"""

from __future__ import annotations

import argparse
from pathlib import Path

import fitz
from sqlalchemy import select, update

from backend.app.db.base import get_iso_now
from backend.app.db.models import KbDocument, KbDocumentInstitute
from backend.app.db.session import get_session
from backend.app.services.kb_ingestion_service import build_kb_storage_key, sha256_hex
from backend.app.services.storage import get_storage_service

ROOT_DIR = Path(__file__).resolve().parents[2]
DEFAULT_RESOURCES_DIR = ROOT_DIR / "resources"
HSC_INSTITUTE_IDS = ("inst_e1eeda3473c3", "inst_test_institute")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Backfill existing LIBRARY KB PDFs to object storage with zero embedding cost."
    )
    parser.add_argument("--dry-run", action="store_true", help="Report actions without uploading or writing DB.")
    parser.add_argument(
        "--enable-student-visible",
        action="store_true",
        help="Also set kb_document_institutes.is_student_visible = 1 for CATCH 25 & TEST INSTITUTE.",
    )
    parser.add_argument(
        "--resources-dir",
        default=str(DEFAULT_RESOURCES_DIR),
        help="Directory containing source PDFs (default: <repo>/resources).",
    )
    args = parser.parse_args()

    resources_dir = Path(args.resources_dir)
    if not resources_dir.exists():
        print(f"Resources directory not found: {resources_dir}")
        return

    pdfs = sorted(resources_dir.glob("*.pdf"))
    if not pdfs:
        print(f"No PDF files found in {resources_dir}")
        return

    storage = None if args.dry_run else get_storage_service()
    matched = 0
    skipped = 0
    missing = 0

    with get_session() as db:
        lib_docs = list(
            db.scalars(
                select(KbDocument).where(KbDocument.visibility == "LIBRARY")
            ).all()
        )
        by_exact = {d.title: d for d in lib_docs}
        by_lower = {d.title.strip().lower(): d for d in lib_docs if d.title}

    for pdf_path in pdfs:
        doc = by_exact.get(pdf_path.stem) or by_lower.get(pdf_path.stem.strip().lower())
        if not doc:
            print(f"[MISSING_DB] {pdf_path.name} (no LIBRARY KbDocument with title '{pdf_path.stem}')")
            missing += 1
            continue

        if doc.storage_key:
            print(f"[SKIP] {pdf_path.name} -> {doc.id} already archived at {doc.storage_key}")
            if args.enable_student_visible and not args.dry_run:
                with get_session() as db:
                    db.execute(
                        update(KbDocumentInstitute)
                        .where(
                            KbDocumentInstitute.document_id == doc.id,
                            KbDocumentInstitute.institute_id.in_(HSC_INSTITUTE_IDS),
                        )
                        .values(is_student_visible=1)
                    )
                    db.commit()
            skipped += 1
            continue

        pdf_bytes = pdf_path.read_bytes()
        with fitz.open(stream=pdf_bytes, filetype="pdf") as pdf_doc:
            page_count = int(len(pdf_doc))
        content_hash = sha256_hex(pdf_bytes)
        storage_key = build_kb_storage_key("LIBRARY", None, doc.id, pdf_path.name)

        if args.dry_run:
            print(
                f"[DRY_RUN] {pdf_path.name} -> {doc.id} ({page_count} pg, {len(pdf_bytes)} bytes) -> {storage_key}"
                + (" [+enable-student-visible]" if args.enable_student_visible else "")
            )
            matched += 1
            continue

        assert storage is not None
        storage.upload_file(pdf_bytes, storage_key, content_type="application/pdf")

        now = get_iso_now()
        with get_session() as db:
            row = db.scalar(select(KbDocument).where(KbDocument.id == doc.id))
            if row:
                row.storage_key = storage_key
                row.file_name = pdf_path.name
                row.file_size_bytes = len(pdf_bytes)
                row.page_count = page_count
                row.content_hash = content_hash
                row.updated_at = now
                if args.enable_student_visible:
                    db.execute(
                        update(KbDocumentInstitute)
                        .where(
                            KbDocumentInstitute.document_id == row.id,
                            KbDocumentInstitute.institute_id.in_(HSC_INSTITUTE_IDS),
                        )
                        .values(is_student_visible=1)
                    )
                db.commit()
        print(f"[UPLOADED] {pdf_path.name} -> {doc.id} ({page_count} pg) -> {storage_key}")
        matched += 1

    print(f"Summary: matched/uploaded={matched}, skipped={skipped}, missing_db={missing}")


if __name__ == "__main__":
    main()
