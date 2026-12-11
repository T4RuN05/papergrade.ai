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
import hashlib
import json
import math
import os
import re
import time
import uuid
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import fitz
from google import genai
from google.genai import types
from sqlalchemy import select

from backend.app.config import settings
from backend.app.db.base import get_iso_now
from backend.app.db.models import KbChunk, KbDocument
from backend.app.db.session import get_session

ROOT_DIR = Path(__file__).resolve().parents[2]
RESOURCES_DIR = ROOT_DIR / "resources"
HELP_DOCS_PATH = ROOT_DIR / "frontend" / "src" / "lib" / "helpDocsData.ts"
# Pacing between embedding batches. Developer-API keys need ~30s; Vertex paid quota does not.
EMBED_BATCH_SLEEP_SECONDS = float(os.getenv("KB_EMBED_SLEEP_SECONDS", "30"))


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _l2_normalize(vec: List[float]) -> List[float]:
    norm = math.sqrt(sum(x * x for x in vec)) or 1.0
    return [x / norm for x in vec]


def _chunk_text(text: str, chunk_size: int = 1200, overlap: int = 150) -> List[str]:
    # Postgres text columns reject NUL bytes, which some PDF text layers contain.
    cleaned = re.sub(r"\s+", " ", (text or "").replace("\x00", "")).strip()
    if not cleaned:
        return []
    chunks: List[str] = []
    start = 0
    while start < len(cleaned):
        end = min(len(cleaned), start + chunk_size)
        chunks.append(cleaned[start:end])
        if end >= len(cleaned):
            break
        start = max(0, end - overlap)
    return chunks


def _extract_pdf_chunks(pdf_path: Path) -> List[str]:
    doc = fitz.open(pdf_path)
    pages_text: List[str] = []
    for idx, page in enumerate(doc):
        txt = (page.get_text("text") or "").strip()
        if txt:
            pages_text.append(f"[Page {idx + 1}] {txt}")
    doc.close()
    return _chunk_text("\n".join(pages_text))


def _extract_help_docs_chunks(ts_path: Path) -> List[str]:
    raw = ts_path.read_text(encoding="utf-8", errors="ignore")
    # Extract readable string literals (titles, descriptions, steps, notes)
    strings = re.findall(r'"([^"\\]{12,})"', raw)
    joined = "\n".join(strings)
    return _chunk_text(joined, chunk_size=1000, overlap=100)


def _build_vertex_client() -> Optional[genai.Client]:
    """Prefer Vertex AI (paid, GA embedding quota) when the GCP service account is configured."""
    try:
        from google.oauth2 import service_account

        sa_data = None
        if settings.GCP_SERVICE_ACCOUNT_JSON:
            sa_data = json.loads(settings.GCP_SERVICE_ACCOUNT_JSON)
        elif settings.GCP_SERVICE_ACCOUNT_PATH.exists():
            with open(settings.GCP_SERVICE_ACCOUNT_PATH, "r", encoding="utf-8") as f:
                sa_data = json.load(f)
        if not sa_data:
            return None

        creds = service_account.Credentials.from_service_account_info(
            sa_data, scopes=["https://www.googleapis.com/auth/cloud-platform"]
        )
        project = settings.GCP_PROJECT_ID or sa_data.get("project_id")
        client = genai.Client(
            vertexai=True,
            project=project,
            location=settings.GCP_LOCATION or "global",
            credentials=creds,
        )
        print(f"[embed] Using Vertex AI project={project} location={settings.GCP_LOCATION or 'global'}")
        return client
    except Exception as exc:
        print(f"[embed] Vertex AI unavailable ({exc}); falling back to API-key pool")
        return None


def _embed_batch(client: genai.Client, texts: List[str]) -> List[List[float]]:
    for attempt in range(6):
        try:
            res = client.models.embed_content(
                model="gemini-embedding-001",
                contents=texts,
                config=types.EmbedContentConfig(
                    task_type="RETRIEVAL_DOCUMENT",
                    output_dimensionality=768,
                ),
            )
            return [_l2_normalize(list(e.values)) for e in res.embeddings]
        except Exception as exc:
            if "429" in str(exc) or "RESOURCE_EXHAUSTED" in str(exc):
                wait_s = 62 + attempt * 10
                print(f"  [429] Rate limited, sleeping {wait_s}s...")
                time.sleep(wait_s)
                continue
            raise
    raise RuntimeError("Exceeded max retries on _embed_batch")


def _ingest_one(
    *,
    institute_id: str,
    title: str,
    doc_type: str,
    subject: Optional[str],
    rel_key: str,
    content_hash: str,
    chunks: List[str],
    client: Optional[genai.Client],
    dry_run: bool,
) -> Tuple[str, int]:
    source_key = f"{rel_key}:{content_hash[:16]}"
    with get_session() as db:
        existing = db.scalar(
            select(KbDocument)
            .where(KbDocument.institute_id == institute_id)
            .where(KbDocument.title == title)
        )
        if existing and existing.source_key == source_key:
            return "SKIPPED", existing.chunk_count

        if dry_run:
            return "DRY_RUN", len(chunks)

        if existing:
            db.delete(existing)
            db.flush()

        doc_id = f"kbd_{uuid.uuid4().hex[:12]}"
        now = get_iso_now()
        doc_row = KbDocument(
            id=doc_id,
            institute_id=institute_id,
            branch_id=None,
            title=title,
            doc_type=doc_type,
            subject=subject,
            source_key=source_key,
            chunk_count=len(chunks),
            created_at=now,
        )
        db.add(doc_row)
        db.flush()

        batch_size = 45
        for i in range(0, len(chunks), batch_size):
            batch_texts = chunks[i : i + batch_size]
            vectors = _embed_batch(client, batch_texts) if client else [None] * len(batch_texts)
            for j, (txt, vec) in enumerate(zip(batch_texts, vectors)):
                db.add(
                    KbChunk(
                        id=f"kbc_{uuid.uuid4().hex[:12]}",
                        document_id=doc_id,
                        institute_id=institute_id,
                        chunk_index=i + j,
                        content=txt,
                        embedding=vec,
                        created_at=now,
                    )
                )
            if client and (i + batch_size) < len(chunks):
                time.sleep(EMBED_BATCH_SLEEP_SECONDS)
        db.commit()
    return "INGESTED", len(chunks)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--institute-id", default="inst_test_institute")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    api_keys = [
        k
        for k in [
            os.getenv("GEMINI_API_KEY") or getattr(settings, "GEMINI_API_KEY", None),
            os.getenv("GEMINI_API_KEY_2") or getattr(settings, "GEMINI_API_KEY_2", None),
            os.getenv("GEMINI_API_KEY_3") or getattr(settings, "GEMINI_API_KEY_3", None),
            os.getenv("GEMINI_API_KEY_4") or getattr(settings, "GEMINI_API_KEY_4", None),
            os.getenv("GEMINI_API_KEY_5") or getattr(settings, "GEMINI_API_KEY_5", None),
        ]
        if k
    ]
    vertex_client = None if args.dry_run else _build_vertex_client()
    clients = (
        [vertex_client]
        if vertex_client
        else ([genai.Client(api_key=k) for k in api_keys] if (api_keys and not args.dry_run) else [])
    )
    client = clients[0] if clients else None

    if HELP_DOCS_PATH.exists():
        h_bytes = HELP_DOCS_PATH.read_bytes()
        h_chunks = _extract_help_docs_chunks(HELP_DOCS_PATH)
        status, cnt = _ingest_one(
            institute_id=args.institute_id,
            title="PaperGrade Platform Manual & Policies",
            doc_type="POLICY",
            subject=None,
            rel_key="frontend/src/lib/helpDocsData.ts",
            content_hash=_sha256_bytes(h_bytes),
            chunks=h_chunks,
            client=client,
            dry_run=args.dry_run,
        )
        print(f"[POLICY] helpDocsData.ts -> {status} ({cnt} chunks)")

    if RESOURCES_DIR.exists():
        for pdf in sorted(RESOURCES_DIR.glob("*.pdf")):
            p_bytes = pdf.read_bytes()
            p_chunks = _extract_pdf_chunks(pdf)
            subj = pdf.stem.split()[0]
            status, cnt = _ingest_one(
                institute_id=args.institute_id,
                title=pdf.stem,
                doc_type="TEXTBOOK",
                subject=subj,
                rel_key=f"resources/{pdf.name}",
                content_hash=_sha256_bytes(p_bytes),
                chunks=p_chunks,
                client=client,
                dry_run=args.dry_run,
            )
            print(f"[TEXTBOOK] {pdf.name} -> {status} ({cnt} chunks)")


if __name__ == "__main__":
    main()
