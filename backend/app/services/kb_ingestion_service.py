"""Shared Knowledge Base extraction, chunking, embedding, and async ingestion service.

Reused by both the web API (`/api/kb/*`) and `backend/scripts/ingest_kb.py`.
Strictly zero-hold DB semantics: extraction, R2 download, and Gemini embedding
calls run outside any database session inside a bounded on-demand thread pool.
"""

from __future__ import annotations

import hashlib
import io
import json
import logging
import math
import os
import re
import time
import uuid
import xml.etree.ElementTree as ET
import zipfile
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import List, Optional, Tuple

import fitz
from google import genai
from google.genai import types
from sqlalchemy import delete, select

from backend.app.chat.key_pool import get_ordered_chat_keys, mark_key_unhealthy
from backend.app.config import settings
from backend.app.db.base import get_iso_now
from backend.app.db.models import ApiUsageEvent, KbChunk, KbDocument, KbFigure
from backend.app.db.session import get_session
from backend.app.services.kb_figures_extractor import (
    build_kb_figure_prefix,
    extract_pdf_figures,
)
from backend.app.services.storage import get_storage_service

logger = logging.getLogger(__name__)

ALLOWED_KB_EXTENSIONS = {".pdf", ".docx", ".txt", ".md"}
ALLOWED_KB_DOC_TYPES = {"TEXTBOOK", "NOTES", "SYLLABUS", "FORMULA_SHEET", "POLICY"}
ALLOWED_KB_VISIBILITIES = {"INSTITUTE", "LIBRARY", "GLOBAL"}

CHUNK_SIZE = 1200
CHUNK_OVERLAP = 150
MAX_CHUNKS_PER_DOCUMENT = 600
MIN_EXTRACTABLE_CHARS = 50
EMBED_BATCH_SIZE = 45
EMBED_BATCH_SLEEP_SECONDS = float(os.getenv("KB_EMBED_SLEEP_SECONDS", "2.0"))

CONTENT_TYPES_BY_EXT = {
    ".pdf": "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".txt": "text/plain; charset=utf-8",
    ".md": "text/markdown; charset=utf-8",
}

_KB_INGEST_POOL = ThreadPoolExecutor(max_workers=2, thread_name_prefix="kb-ingest")


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def l2_normalize(vec: List[float]) -> List[float]:
    norm = math.sqrt(sum(x * x for x in vec)) or 1.0
    return [x / norm for x in vec]


def build_kb_storage_key(
    visibility: str,
    institute_id: Optional[str],
    doc_id: str,
    file_name: str,
) -> str:
    ext = Path(file_name or "document.pdf").suffix.lower()
    if ext not in ALLOWED_KB_EXTENSIONS:
        ext = ".bin"
    if visibility == "GLOBAL":
        scope = "global"
    elif visibility == "LIBRARY":
        scope = "library"
    else:
        scope = institute_id or "unscoped"
    return f"kb/{scope}/{doc_id}/source{ext}"


def extract_text_and_pages(file_bytes: bytes, file_name: str) -> Tuple[str, Optional[int]]:
    """Extract clean text and optional page count from PDF, DOCX, TXT, or MD bytes."""
    ext = Path(file_name or "").suffix.lower()
    if ext == ".pdf":
        doc = fitz.open(stream=file_bytes, filetype="pdf")
        try:
            page_count = int(len(doc))
            pages_text: List[str] = []
            for idx, page in enumerate(doc):
                txt = (page.get_text("text") or "").strip()
                if txt:
                    pages_text.append(f"[Page {idx + 1}] {txt}")
            return "\n".join(pages_text), page_count
        finally:
            doc.close()

    if ext == ".docx":
        with zipfile.ZipFile(io.BytesIO(file_bytes)) as zf:
            xml_bytes = zf.read("word/document.xml")
        root = ET.fromstring(xml_bytes)
        ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
        paragraphs: List[str] = []
        for p_elem in root.findall(".//w:p", ns):
            parts = [t.text for t in p_elem.findall(".//w:t", ns) if t.text]
            if parts:
                paragraphs.append("".join(parts))
        return "\n".join(paragraphs), None

    if ext in (".txt", ".md"):
        return file_bytes.decode("utf-8", errors="replace"), None

    raise ValueError(f"Unsupported KB file extension: {ext or '(none)'}")


def chunk_text(
    text: str,
    chunk_size: int = CHUNK_SIZE,
    overlap: int = CHUNK_OVERLAP,
    max_chunks: int = MAX_CHUNKS_PER_DOCUMENT,
) -> List[str]:
    """Strip NUL bytes, collapse whitespace, chunk with overlap, and cap chunk count."""
    cleaned = re.sub(r"\s+", " ", (text or "").replace("\x00", "")).strip()
    if not cleaned:
        return []
    chunks: List[str] = []
    start = 0
    while start < len(cleaned) and len(chunks) < max_chunks:
        end = min(len(cleaned), start + chunk_size)
        chunks.append(cleaned[start:end])
        if end >= len(cleaned):
            break
        start = max(0, end - overlap)
    return chunks


def _build_vertex_client() -> Optional[genai.Client]:
    """Prefer Vertex AI paid embedding quota when GCP service account is configured."""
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
        return genai.Client(
            vertexai=True,
            project=project,
            location=settings.GCP_LOCATION or "global",
            credentials=creds,
        )
    except Exception as exc:
        logger.debug("Vertex AI embedding client unavailable (%s); falling back to API-key pool.", exc)
        return None


def _embed_single_batch_with_client(client: genai.Client, texts: List[str]) -> List[List[float]]:
    for attempt in range(5):
        try:
            res = client.models.embed_content(
                model="gemini-embedding-001",
                contents=texts,
                config=types.EmbedContentConfig(
                    task_type="RETRIEVAL_DOCUMENT",
                    output_dimensionality=768,
                ),
            )
            return [l2_normalize(list(e.values)) for e in res.embeddings]
        except Exception as exc:
            msg = str(exc)
            if "429" in msg or "RESOURCE_EXHAUSTED" in msg:
                wait_s = min(65, 10 * (attempt + 1))
                logger.warning("KB embed batch hit 429; sleeping %ss (attempt %d/5).", wait_s, attempt + 1)
                time.sleep(wait_s)
                continue
            raise
    raise RuntimeError("Exceeded max retries while embedding KB chunks.")


def embed_document_chunks(texts: List[str]) -> List[List[float]]:
    """Embed document chunks using Vertex AI first, falling back to the Gemini API key pool."""
    if not texts:
        return []

    vertex_client = _build_vertex_client()
    all_vectors: List[List[float]] = []

    for start in range(0, len(texts), EMBED_BATCH_SIZE):
        batch = texts[start : start + EMBED_BATCH_SIZE]
        vectors: Optional[List[List[float]]] = None

        if vertex_client is not None:
            try:
                vectors = _embed_single_batch_with_client(vertex_client, batch)
            except Exception as exc:
                logger.warning("Vertex KB embedding failed (%s); disabling Vertex for remaining batches and falling back to API-key pool.", exc)
                vertex_client = None

        if vectors is None:
            from backend.app.chat.vector_store import _get_client

            keys = get_ordered_chat_keys()
            if not keys:
                raise RuntimeError("No Gemini/Vertex credentials configured for KB embedding.")
            last_exc: Optional[Exception] = None
            for api_key in keys:
                try:
                    pool_client = _get_client(api_key)
                    vectors = _embed_single_batch_with_client(pool_client, batch)
                    break
                except Exception as exc:
                    last_exc = exc
                    mark_key_unhealthy(api_key)
            if vectors is None:
                raise RuntimeError(f"KB embedding failed across all API keys: {last_exc}")

        all_vectors.extend(vectors)
        if vertex_client is None and (start + EMBED_BATCH_SIZE) < len(texts):
            time.sleep(EMBED_BATCH_SLEEP_SECONDS)

    return all_vectors


def ingest_kb_document_sync(
    doc_id: str,
    storage_key: Optional[str],
    file_bytes: Optional[bytes] = None,
    file_name: str = "",
) -> None:
    """Extract, chunk, embed, extract PDF figures, and persist with zero DB hold during I/O."""
    started = time.perf_counter()
    try:
        # Tiny read-only session closed immediately before any network/CPU I/O
        doc_visibility = "INSTITUTE"
        doc_institute_id: Optional[str] = None
        with get_session() as db:
            meta = db.scalar(select(KbDocument).where(KbDocument.id == doc_id))
            if not meta:
                logger.info("KB document %s was deleted before ingestion started; aborting.", doc_id)
                return
            doc_visibility = str(meta.visibility or "INSTITUTE")
            doc_institute_id = meta.institute_id

        raw_bytes = file_bytes
        if raw_bytes is None:
            if not storage_key:
                raise ValueError("Source file is missing; cannot re-embed document.")
            raw_bytes = get_storage_service().download_file(storage_key)

        effective_name = file_name or storage_key or ""
        is_pdf = Path(effective_name).suffix.lower() == ".pdf"

        extracted_text, page_count = extract_text_and_pages(raw_bytes, effective_name)
        if len((extracted_text or "").strip()) < MIN_EXTRACTABLE_CHARS:
            raise ValueError(
                "Document contains insufficient extractable text (likely scanned/image-only). "
                "Please upload a text-selectable PDF, DOCX, TXT, or MD file."
            )

        chunks = chunk_text(extracted_text)
        if not chunks:
            raise ValueError("No readable chunks could be extracted from this document.")

        vectors = embed_document_chunks(chunks)
        if len(vectors) != len(chunks):
            raise RuntimeError(
                f"Embedding vector count mismatch ({len(vectors)} vectors for {len(chunks)} chunks)."
            )

        # Generic $0 PyMuPDF figure extraction (strictly outside any DB session)
        extracted_figures = []
        if is_pdf:
            try:
                extracted_figures = extract_pdf_figures(
                    raw_bytes,
                    visibility=doc_visibility,
                    institute_id=doc_institute_id,
                    doc_id=doc_id,
                )
            except Exception as fig_exc:
                logger.warning(
                    "PDF figure extraction failed for doc %s (%s); continuing with text chunks.",
                    doc_id,
                    fig_exc,
                )
                extracted_figures = []

        if extracted_figures:
            storage = get_storage_service()
            fig_prefix = build_kb_figure_prefix(doc_visibility, doc_institute_id, doc_id)
            try:
                storage.delete_prefix(fig_prefix)
            except Exception as exc:
                logger.debug("Could not clear old figure prefix %s: %s", fig_prefix, exc)
            uploaded_figures = []
            for fig in extracted_figures:
                webp_bytes = fig.pop("webp_bytes", None)
                if not webp_bytes:
                    continue
                try:
                    storage.upload_file(webp_bytes, fig["r2_key"], content_type="image/webp")
                    uploaded_figures.append(fig)
                except Exception as up_exc:
                    logger.warning(
                        "Failed uploading figure %s for doc %s: %s",
                        fig.get("r2_key"),
                        doc_id,
                        up_exc,
                    )
            extracted_figures = uploaded_figures

        now = get_iso_now()
        duration_ms = int((time.perf_counter() - started) * 1000)
        approx_tokens = sum(max(1, len(c) // 4) for c in chunks)

        with get_session() as db:
            doc = db.scalar(select(KbDocument).where(KbDocument.id == doc_id))
            if not doc:
                logger.info("KB document %s was deleted before ingestion finished; discarding chunks.", doc_id)
                return

            db.execute(delete(KbChunk).where(KbChunk.document_id == doc_id))
            db.flush()

            for idx, (txt, vec) in enumerate(zip(chunks, vectors)):
                db.add(
                    KbChunk(
                        id=f"kbc_{uuid.uuid4().hex[:12]}",
                        document_id=doc_id,
                        institute_id=doc.institute_id,
                        chunk_index=idx,
                        content=txt,
                        embedding=vec,
                        created_at=now,
                    )
                )

            if is_pdf:
                existing_figs = db.scalars(
                    select(KbFigure).where(KbFigure.document_id == doc_id)
                ).all()
                has_legacy_seeded = any(
                    str(ef.r2_key or "").startswith("kb-figures/") for ef in existing_figs
                )
                # Preserve seeded legacy HSC figures when re-embedding yields 0 new crops
                if extracted_figures or not has_legacy_seeded:
                    db.execute(delete(KbFigure).where(KbFigure.document_id == doc_id))
                    db.flush()
                    for fig in extracted_figures:
                        db.add(
                            KbFigure(
                                id=f"kbf_{uuid.uuid4().hex[:12]}",
                                document_id=doc_id,
                                institute_id=doc.institute_id,
                                pdf_page=int(fig["pdf_page"]),
                                printed_page=fig.get("printed_page"),
                                chapter_title=fig.get("chapter_title"),
                                fig_label=str(fig["fig_label"]),
                                fig_num=str(fig["fig_num"]),
                                caption=fig.get("caption"),
                                semantic_caption=fig.get("semantic_caption"),
                                keywords_json=None,
                                r2_key=str(fig["r2_key"]),
                                width=fig.get("width"),
                                height=fig.get("height"),
                                is_valid_diagram=1,
                                created_at=now,
                            )
                        )
                    doc.figure_count = len(extracted_figures)
                else:
                    doc.figure_count = len(existing_figs)

            doc.chunk_count = len(chunks)
            doc.page_count = page_count
            doc.status = "READY"
            doc.error_message = None
            doc.updated_at = now

            db.add(
                ApiUsageEvent(
                    id=f"use_{uuid.uuid4().hex[:12]}",
                    timestamp=now,
                    exam_id=None,
                    batch_id=None,
                    submission_id=None,
                    request_purpose="KB_EMBED_INGEST",
                    model_name="gemini-embedding-001",
                    input_tokens=approx_tokens,
                    output_tokens=0,
                    total_tokens=approx_tokens,
                    duration_ms=duration_ms,
                    success=1,
                    estimated_cost_usd=0.0,
                    pricing_version="2027-01-01",
                )
            )
            db.commit()
    except Exception as exc:
        logger.exception("KB ingestion failed for document %s", doc_id)
        try:
            now = get_iso_now()
            with get_session() as db:
                doc = db.scalar(select(KbDocument).where(KbDocument.id == doc_id))
                if doc:
                    doc.status = "FAILED"
                    doc.error_message = str(exc)[:400]
                    doc.updated_at = now
                    db.commit()
        except Exception:
            logger.exception("Could not record FAILED status for KB document %s", doc_id)


def enqueue_kb_ingestion(
    doc_id: str,
    storage_key: Optional[str],
    file_bytes: Optional[bytes] = None,
    file_name: str = "",
) -> None:
    """Dispatch KB ingestion onto the bounded on-demand executor."""
    _KB_INGEST_POOL.submit(ingest_kb_document_sync, doc_id, storage_key, file_bytes, file_name)


def fail_stale_processing_kb_documents(stale_minutes: int = 15, stale_only: bool = False) -> int:
    """One-shot startup cleanup marking orphaned PROCESSING KB docs as FAILED."""
    cutoff = (datetime.now(timezone.utc) - timedelta(minutes=stale_minutes)).isoformat()
    now = get_iso_now()
    count = 0
    try:
        with get_session() as db:
            rows = db.scalars(
                select(KbDocument).where(KbDocument.status == "PROCESSING")
            ).all()
            for doc in rows:
                stamp = doc.updated_at or doc.created_at or ""
                if (not stale_only) or (not stamp) or (stamp <= cutoff):
                    doc.status = "FAILED"
                    doc.error_message = "Interrupted by server restart — click Re-embed to retry."
                    doc.updated_at = now
                    count += 1
            if count:
                db.commit()
    except Exception as exc:
        logger.debug("Skipping stale KB document cleanup: %s", exc)
    return count
