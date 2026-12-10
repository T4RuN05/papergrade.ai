"""Lightweight pgvector / SQLite vector store for PaperGrade KB (Zero heavy ML deps)."""

from __future__ import annotations

import math
import re
from typing import Any, Dict, List, Optional

from google import genai
from google.genai import types
from sqlalchemy import or_, select, text
from sqlalchemy.orm import Session

from backend.app.chat.key_pool import get_ordered_chat_keys, mark_key_unhealthy
from backend.app.db.models import KbChunk, KbDocument

_PAGE_RE = re.compile(r"\[Page\s+(\d+)\]", re.IGNORECASE)

_SUBJECT_ALIASES = {
    "mathematics": "maths",
    "math": "maths",
    "maths": "maths",
    "physics": "physics",
    "phy": "physics",
    "chemistry": "chemistry",
    "chem": "chemistry",
    "biology": "biology",
    "bio": "biology",
}


def _normalize_subject_filter(subject: Optional[str]) -> Optional[str]:
    if not subject:
        return None
    s = subject.strip().lower()
    if s in _SUBJECT_ALIASES:
        return _SUBJECT_ALIASES[s]
    for k, v in _SUBJECT_ALIASES.items():
        if k in s:
            return v
    return s


def _l2_normalize(vec: List[float]) -> List[float]:
    norm = math.sqrt(sum(x * x for x in vec)) or 1.0
    return [x / norm for x in vec]


def embed_texts_batch(texts: List[str]) -> List[Optional[List[float]]]:
    """Embed a batch of short texts using a single batched gemini-embedding-001 call per <=100 items."""
    clean = [str(t or "").strip()[:1800] for t in texts]
    if not clean:
        return []
    keys = get_ordered_chat_keys()
    if not keys:
        return [None] * len(clean)

    results: List[Optional[List[float]]] = [None] * len(clean)
    chunk_size = 100
    for start in range(0, len(clean), chunk_size):
        batch = [t if t else "general exam question" for t in clean[start:start + chunk_size]]
        for api_key in keys:
            try:
                client = genai.Client(api_key=api_key)
                res = client.models.embed_content(
                    model="gemini-embedding-001",
                    contents=batch,
                    config=types.EmbedContentConfig(
                        task_type="RETRIEVAL_QUERY",
                        output_dimensionality=768,
                    ),
                )
                embs = getattr(res, "embeddings", None) or []
                for idx, emb in enumerate(embs):
                    vals = list(getattr(emb, "values", []) or [])
                    if vals:
                        results[start + idx] = _l2_normalize(vals)
                break
            except Exception:
                mark_key_unhealthy(api_key)
    return results


def embed_query(query: str) -> Optional[List[float]]:
    keys = get_ordered_chat_keys()
    if not keys or not query.strip():
        return None
    last_exc: Optional[Exception] = None
    for api_key in keys:
        try:
            client = genai.Client(api_key=api_key)
            res = client.models.embed_content(
                model="gemini-embedding-001",
                contents=query.strip(),
                config=types.EmbedContentConfig(
                    task_type="RETRIEVAL_QUERY",
                    output_dimensionality=768,
                ),
            )
            return _l2_normalize(list(res.embeddings[0].values))
        except Exception as exc:
            last_exc = exc
            mark_key_unhealthy(api_key)
    if last_exc is not None:
        raise last_exc
    return None


def search_kb(
    db: Session,
    institute_id: Optional[str],
    query_vec: Optional[List[float]],
    top_k: int = 4,
) -> List[Dict[str, Any]]:
    if not query_vec:
        return []

    dialect = db.bind.dialect.name if db.bind else "sqlite"
    if dialect == "postgresql":
        vec_lit = "[" + ",".join(f"{float(x):.6f}" for x in query_vec) + "]"
        sql = text(
            """
            SELECT d.title, d.doc_type, d.subject, c.content,
                   1 - (c.embedding <=> CAST(:qvec AS vector)) AS score
            FROM kb_chunks c
            JOIN kb_documents d ON d.id = c.document_id
            WHERE c.embedding IS NOT NULL
              AND (:inst_id IS NULL OR c.institute_id = :inst_id OR d.doc_type = 'TEXTBOOK')
            ORDER BY c.embedding <=> CAST(:qvec AS vector)
            LIMIT :k
            """
        )
        rows = db.execute(sql, {"qvec": vec_lit, "inst_id": institute_id, "k": top_k}).all()
        return [
            {
                "title": r[0],
                "doc_type": r[1],
                "subject": r[2],
                "content": r[3],
                "score": round(float(r[4] or 0.0), 4),
            }
            for r in rows
        ]

    # SQLite fallback: pure-Python dot product
    q = select(KbChunk, KbDocument).join(KbDocument, KbChunk.document_id == KbDocument.id)
    if institute_id:
        q = q.where(or_(KbChunk.institute_id == institute_id, KbDocument.doc_type == "TEXTBOOK"))
    scored: List[Dict[str, Any]] = []
    for chunk, doc in db.execute(q).all():
        if not chunk.embedding:
            continue
        score = sum(a * b for a, b in zip(query_vec, chunk.embedding))
        scored.append({
            "title": doc.title,
            "doc_type": doc.doc_type,
            "subject": doc.subject,
            "content": chunk.content,
            "score": round(float(score), 4),
        })
    scored.sort(key=lambda x: x["score"], reverse=True)
    return scored[:top_k]


def _extract_pdf_page(content: Optional[str]) -> Optional[int]:
    if not content:
        return None
    m = _PAGE_RE.search(content)
    if not m:
        return None
    try:
        return int(m.group(1))
    except Exception:
        return None


def search_textbook_chunks(
    db: Session,
    query_vec: Optional[List[float]],
    subject: Optional[str] = None,
    top_k: int = 3,
) -> List[Dict[str, Any]]:
    """Shared cross-institute semantic lookup strictly across doc_type='TEXTBOOK'."""
    if not query_vec:
        return []
    norm_subj = _normalize_subject_filter(subject)
    dialect = db.bind.dialect.name if db.bind else "sqlite"

    if dialect == "postgresql":
        vec_lit = "[" + ",".join(f"{float(x):.6f}" for x in query_vec) + "]"
        subj_filter = "AND LOWER(COALESCE(d.subject, '')) LIKE :subj_like" if norm_subj else ""
        sql = text(
            f"""
            SELECT d.title, d.subject, c.chunk_index, c.content,
                   1 - (c.embedding <=> CAST(:qvec AS vector)) AS score
            FROM kb_chunks c
            JOIN kb_documents d ON d.id = c.document_id
            WHERE d.doc_type = 'TEXTBOOK'
              AND c.embedding IS NOT NULL
              {subj_filter}
            ORDER BY c.embedding <=> CAST(:qvec AS vector)
            LIMIT :k
            """
        )
        params: Dict[str, Any] = {"qvec": vec_lit, "k": top_k}
        if norm_subj:
            params["subj_like"] = f"%{norm_subj}%"
        rows = db.execute(sql, params).all()
        if not rows and norm_subj:
            # Retry without subject filter if textbook subject label differs
            sql_all = text(
                """
                SELECT d.title, d.subject, c.chunk_index, c.content,
                       1 - (c.embedding <=> CAST(:qvec AS vector)) AS score
                FROM kb_chunks c
                JOIN kb_documents d ON d.id = c.document_id
                WHERE d.doc_type = 'TEXTBOOK'
                  AND c.embedding IS NOT NULL
                ORDER BY c.embedding <=> CAST(:qvec AS vector)
                LIMIT :k
                """
            )
            rows = db.execute(sql_all, {"qvec": vec_lit, "k": top_k}).all()
        return [
            {
                "title": r[0],
                "subject": r[1],
                "chunk_index": int(r[2] or 0),
                "content": r[3],
                "score": round(float(r[4] or 0.0), 4),
                "page_number": _extract_pdf_page(r[3]),
            }
            for r in rows
        ]

    q = (
        select(KbChunk, KbDocument)
        .join(KbDocument, KbChunk.document_id == KbDocument.id)
        .where(KbDocument.doc_type == "TEXTBOOK")
    )
    scored: List[Dict[str, Any]] = []
    for chunk, doc in db.execute(q).all():
        if not chunk.embedding:
            continue
        if norm_subj and norm_subj not in (doc.subject or "").lower():
            continue
        score = sum(a * b for a, b in zip(query_vec, chunk.embedding))
        scored.append({
            "title": doc.title,
            "subject": doc.subject,
            "chunk_index": int(chunk.chunk_index or 0),
            "content": chunk.content,
            "score": round(float(score), 4),
            "page_number": _extract_pdf_page(chunk.content),
        })
    scored.sort(key=lambda x: x["score"], reverse=True)
    return scored[:top_k]
