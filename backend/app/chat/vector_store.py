"""Lightweight pgvector / SQLite vector store for PaperGrade KB (Zero heavy ML deps)."""

from __future__ import annotations

import math
import os
from typing import Any, Dict, List, Optional

from google import genai
from google.genai import types
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from backend.app.chat.key_pool import get_ordered_chat_keys, mark_key_unhealthy
from backend.app.db.models import KbChunk, KbDocument


def _l2_normalize(vec: List[float]) -> List[float]:
    norm = math.sqrt(sum(x * x for x in vec)) or 1.0
    return [x / norm for x in vec]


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
              AND (:inst_id IS NULL OR c.institute_id = :inst_id)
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
        q = q.where(KbChunk.institute_id == institute_id)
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
