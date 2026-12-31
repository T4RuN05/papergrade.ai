"""Idempotent one-time seeder: load existing HSC kb_figures_index.json into `kb_figures`.

Cost: $0.00 (no LLM calls, no R2 re-uploads).
Links each entry to its matching `LIBRARY` `kb_documents` row by normalized title.

Usage:
    python -m backend.scripts.seed_kb_figures_from_json --dry-run
    python -m backend.scripts.seed_kb_figures_from_json
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.app.db.base import get_iso_now
from backend.app.db.models import KbDocument, KbFigure
from backend.app.db.session import get_session

_DEFAULT_INDEX_PATH = (
    Path(__file__).resolve().parents[1] / "app" / "data" / "kb_figures_index.json"
)


def _norm_title(title: str) -> str:
    return re.sub(r"\.pdf$", "", str(title or ""), flags=re.IGNORECASE).strip().lower()


def seed_kb_figures(
    db: Session,
    *,
    index_path: Path = _DEFAULT_INDEX_PATH,
    dry_run: bool = False,
) -> Dict[str, object]:
    """Upsert figures from JSON into `kb_figures` linked to `LIBRARY` `kb_documents`."""
    raw = json.loads(index_path.read_text(encoding="utf-8"))
    entries: List[dict] = raw.get("figures") or []

    lib_docs = db.scalars(
        select(KbDocument).where(KbDocument.visibility == "LIBRARY")
    ).all()
    title_to_doc: Dict[str, KbDocument] = {
        _norm_title(doc.title): doc for doc in lib_docs if doc.title
    }

    now = get_iso_now()
    inserted = 0
    updated = 0
    skipped = 0
    unmatched_books: Set[str] = set()
    touched_doc_ids: Set[str] = set()
    matched_pairs: List[Tuple[str, str]] = []

    existing_ids = {
        str(fid): fig
        for fid, fig in db.execute(select(KbFigure.id, KbFigure)).all()
    }

    for entry in entries:
        raw_id = str(entry.get("id") or "").strip()
        book_title = str(entry.get("book_title") or "").strip()
        r2_key = str(entry.get("r2_key") or "").strip()
        if not raw_id or not book_title or not r2_key:
            skipped += 1
            continue

        doc = title_to_doc.get(_norm_title(book_title))
        if not doc:
            unmatched_books.add(book_title)
            skipped += 1
            continue

        fig_id = raw_id if raw_id.startswith("kbf_") else f"kbf_{raw_id}"
        kw_json = json.dumps(entry.get("keywords") or [], ensure_ascii=False)
        is_valid = 0 if entry.get("is_valid_diagram") is False else 1
        touched_doc_ids.add(doc.id)

        existing: Optional[KbFigure] = existing_ids.get(fig_id)
        if existing:
            if not dry_run:
                existing.document_id = doc.id
                existing.institute_id = None
                existing.pdf_page = int(entry.get("pdf_page") or 1)
                existing.printed_page = entry.get("printed_page")
                existing.chapter_title = entry.get("chapter_title")
                existing.fig_label = str(entry.get("fig_label") or "Diagram")
                existing.fig_num = str(entry.get("fig_num") or "")
                existing.caption = entry.get("caption")
                existing.semantic_caption = entry.get("semantic_caption")
                existing.keywords_json = kw_json
                existing.r2_key = r2_key
                existing.width = entry.get("width")
                existing.height = entry.get("height")
                existing.is_valid_diagram = is_valid
            updated += 1
        else:
            if not dry_run:
                db.add(
                    KbFigure(
                        id=fig_id,
                        document_id=doc.id,
                        institute_id=None,
                        pdf_page=int(entry.get("pdf_page") or 1),
                        printed_page=entry.get("printed_page"),
                        chapter_title=entry.get("chapter_title"),
                        fig_label=str(entry.get("fig_label") or "Diagram"),
                        fig_num=str(entry.get("fig_num") or ""),
                        caption=entry.get("caption"),
                        semantic_caption=entry.get("semantic_caption"),
                        keywords_json=kw_json,
                        r2_key=r2_key,
                        width=entry.get("width"),
                        height=entry.get("height"),
                        is_valid_diagram=is_valid,
                        created_at=now,
                    )
                )
            inserted += 1

    if not dry_run:
        db.flush()
        for doc_id in sorted(touched_doc_ids):
            cnt = int(
                db.scalar(
                    select(func.count(KbFigure.id)).where(KbFigure.document_id == doc_id)
                )
                or 0
            )
            doc = db.scalar(select(KbDocument).where(KbDocument.id == doc_id))
            if doc:
                doc.figure_count = cnt
                matched_pairs.append((doc.title, str(cnt)))
        db.commit()
    else:
        for doc_id in sorted(touched_doc_ids):
            doc = db.scalar(select(KbDocument).where(KbDocument.id == doc_id))
            if doc:
                matched_pairs.append((doc.title, "dry-run"))

    return {
        "total_json": len(entries),
        "inserted": inserted,
        "updated": updated,
        "skipped": skipped,
        "matched_books": matched_pairs,
        "unmatched_books": sorted(unmatched_books),
        "dry_run": dry_run,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Seed kb_figures from kb_figures_index.json.")
    parser.add_argument("--dry-run", action="store_true", help="Report matches without writing to DB.")
    parser.add_argument("--index", type=str, default=None, help="Override path to kb_figures_index.json.")
    args = parser.parse_args()

    idx_path = Path(args.index) if args.index else _DEFAULT_INDEX_PATH
    with get_session() as db:
        summary = seed_kb_figures(db, index_path=idx_path, dry_run=args.dry_run)
    print(json.dumps(summary, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
