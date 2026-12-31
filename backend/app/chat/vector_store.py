"""Lightweight pgvector / SQLite vector store for PaperGrade KB (Zero heavy ML deps)."""

from __future__ import annotations

import math
import re
import threading
from typing import Any, Dict, List, Optional

from google import genai
from google.genai import types
from sqlalchemy import and_, exists, or_, select, text
from sqlalchemy.orm import Session

from backend.app.chat.key_pool import get_ordered_chat_keys, mark_key_unhealthy
from backend.app.db.models import KbChunk, KbDocument, KbDocumentInstitute

_CLIENT_LOCK = threading.Lock()
_GENAI_CLIENTS: Dict[str, genai.Client] = {}


def _get_client(api_key: str) -> genai.Client:
    """Reuse one genai.Client per API key to avoid fresh TLS handshakes on every turn."""
    with _CLIENT_LOCK:
        client = _GENAI_CLIENTS.get(api_key)
        if client is None:
            client = genai.Client(api_key=api_key)
            _GENAI_CLIENTS[api_key] = client
        return client

_PAGE_RE = re.compile(r"\[Page\s+(\d+)\]", re.IGNORECASE)
_TOK_RE = re.compile(r"[a-z0-9]+(?:[-.][a-z0-9]+)*")
_QUERY_STOPWORDS = frozenset({
    # Hinglish conversational filler (keeps semantic query untouched while removing lexical noise)
    "ka", "ki", "ke", "ko", "me", "mein", "se", "ne", "par", "pe", "ya", "aur",
    "kya", "hai", "hain", "kaise", "kaisa", "karta", "karti", "karte", "kar", "kare",
    "samjhao", "batao", "bataiye", "saath", "pehle", "kisi", "bhi", "agar", "toh",
    "kyu", "kyon", "ho", "hota", "hoti", "hote", "jata", "jati", "gaya", "gayi",
    "lage", "sakta", "sakti",
    # English function words
    "explain", "derive", "what", "why", "how", "when", "where", "which", "the",
    "for", "and", "or", "in", "of", "to", "a", "an", "is", "are", "with",
    "from", "by", "on", "at", "as", "it", "this", "that",
})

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
                client = _get_client(api_key)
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
            client = _get_client(api_key)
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


def _extract_query_tokens(query: str) -> List[str]:
    """Extract normalized alphanumeric/equation tokens and hyphen splits from a query."""
    raw = _TOK_RE.findall((query or "").lower())
    out: List[str] = []
    seen: set[str] = set()
    for t in raw:
        if len(t) < 2 or t in _QUERY_STOPWORDS:
            continue
        if t not in seen:
            seen.add(t)
            out.append(t)
        if "-" in t:
            for part in t.split("-"):
                if len(part) >= 2 and part not in _QUERY_STOPWORDS and part not in seen:
                    seen.add(part)
                    out.append(part)
    return out


def _has_boundary_match(clow: str, token: str) -> bool:
    """Fast O(n) substring search with alphanumeric boundary checks (<1 ms/query)."""
    start = 0
    tlen = len(token)
    clen = len(clow)
    while True:
        idx = clow.find(token, start)
        if idx == -1:
            return False
        left_ok = idx == 0 or not clow[idx - 1].isalnum()
        right_idx = idx + tlen
        right_ok = right_idx >= clen or not clow[right_idx].isalnum()
        if left_ok and right_ok:
            return True
        start = idx + 1


def _compute_token_coverage(q_toks: List[str], content: Optional[str]) -> float:
    """Boundary-aware lexical coverage ratio in [0.0, 1.0] without regex-compile loops."""
    if not q_toks or not content:
        return 0.0
    clow = content.lower()
    hits = 0.0
    for t in q_toks:
        if _has_boundary_match(clow, t):
            hits += 1.0
        elif len(t) >= 4 and t in clow:
            hits += 0.75
    return hits / len(q_toks)


def _rerank_kb_candidates(
    candidates: List[Dict[str, Any]],
    query: str,
    top_k: int,
) -> List[Dict[str, Any]]:
    """Apply converged cosine-anchored token rerank (0.80*cos + 0.20*cov) and OOS gate."""
    q_toks = _extract_query_tokens(query)
    reranked: List[Dict[str, Any]] = []
    for item in candidates:
        cos_sim = float(item.get("cos_sim") or 0.0)
        cov = _compute_token_coverage(q_toks, item.get("content")) if q_toks else 0.0
        final_score = (0.80 * cos_sim + 0.20 * cov) if q_toks else cos_sim
        accepted = (
            (cos_sim >= 0.69 or (final_score >= 0.63 and cos_sim >= 0.60))
            if q_toks
            else (cos_sim >= 0.63)
        )
        if not accepted:
            continue
        reranked.append({
            "document_id": item.get("document_id"),
            "visibility": item.get("visibility"),
            "title": item["title"],
            "doc_type": item["doc_type"],
            "subject": item["subject"],
            "content": item["content"],
            "score": round(final_score, 4),
            "cos_sim": round(cos_sim, 4),
            "page_number": _extract_pdf_page(item.get("content")),
            "chunk_index": int(item.get("chunk_index") or 0),
            "has_source_file": bool(item.get("has_source_file")),
            "file_name": item.get("file_name"),
            "page_count": item.get("page_count"),
            "is_student_visible": bool(item.get("is_student_visible")),
        })
    reranked.sort(key=lambda x: x["score"], reverse=True)
    return reranked[:top_k]


def search_kb(
    db: Session,
    institute_id: Optional[str],
    query_vec: Optional[List[float]],
    top_k: int = 4,
    query: str = "",
    branch_id: Optional[str] = None,
    allow_all_institutes: bool = False,
) -> List[Dict[str, Any]]:
    """Two-stage retrieval with strict 3-tier visibility isolation (GLOBAL / LIBRARY / INSTITUTE)."""
    if not query_vec:
        return []

    cand_k = max(24, top_k * 6)
    dialect = db.bind.dialect.name if db.bind else "sqlite"
    if dialect == "postgresql":
        vec_lit = "[" + ",".join(f"{float(x):.6f}" for x in query_vec) + "]"
        # Single-transaction PgBouncer settings for filtered HNSW iterative scan
        db.execute(text("SET LOCAL hnsw.iterative_scan = 'relaxed_order'; SET LOCAL hnsw.ef_search = 64;"))
        if institute_id:
            branch_clause = (
                "AND (d2.branch_id IS NULL OR d2.branch_id = :branch_id)"
                if branch_id
                else ""
            )
            sql = text(
                f"""
                WITH cand AS (
                  SELECT c.id, c.document_id, c.chunk_index, c.content,
                         1 - ((c.embedding::halfvec(768)) <=> CAST(:qvec AS halfvec(768))) AS cos_sim
                  FROM kb_chunks c
                  WHERE c.embedding IS NOT NULL
                    AND c.document_id = ANY(ARRAY(
                      SELECT d2.id
                      FROM kb_documents d2
                      WHERE d2.status = 'READY'
                        AND d2.enable_embeddings = 1
                        AND (
                          d2.visibility = 'GLOBAL'
                          OR (
                            d2.visibility = 'INSTITUTE'
                            AND d2.institute_id = :inst_id
                            {branch_clause}
                          )
                          OR (
                            d2.visibility = 'LIBRARY'
                            AND EXISTS (
                              SELECT 1 FROM kb_document_institutes g
                              WHERE g.document_id = d2.id AND g.institute_id = :inst_id
                            )
                          )
                        )
                    ))
                  ORDER BY (c.embedding::halfvec(768)) <=> CAST(:qvec AS halfvec(768))
                  LIMIT :cand_k
                )
                SELECT d.id, d.visibility, d.title, d.doc_type, d.subject, c.content, c.cos_sim,
                       d.storage_key, d.file_name, d.page_count,
                       CASE
                         WHEN d.visibility = 'INSTITUTE' THEN COALESCE(d.is_student_visible, 0)
                         WHEN d.visibility = 'LIBRARY' THEN COALESCE((
                           SELECT g2.is_student_visible FROM kb_document_institutes g2
                           WHERE g2.document_id = d.id AND g2.institute_id = :inst_id LIMIT 1
                         ), 0)
                         ELSE 0
                       END AS eff_student_visible,
                       c.chunk_index
                FROM cand c
                JOIN kb_documents d ON d.id = c.document_id
                """
            )
            params: Dict[str, Any] = {
                "qvec": vec_lit,
                "inst_id": institute_id,
                "cand_k": cand_k,
            }
            if branch_id:
                params["branch_id"] = branch_id
            rows = db.execute(sql, params).all()
        elif allow_all_institutes:
            sql = text(
                """
                WITH cand AS (
                  SELECT c.id, c.document_id, c.chunk_index, c.content,
                         1 - ((c.embedding::halfvec(768)) <=> CAST(:qvec AS halfvec(768))) AS cos_sim
                  FROM kb_chunks c
                  WHERE c.embedding IS NOT NULL
                    AND c.document_id = ANY(ARRAY(
                      SELECT d2.id FROM kb_documents d2
                      WHERE d2.status = 'READY' AND d2.enable_embeddings = 1
                    ))
                  ORDER BY (c.embedding::halfvec(768)) <=> CAST(:qvec AS halfvec(768))
                  LIMIT :cand_k
                )
                SELECT d.id, d.visibility, d.title, d.doc_type, d.subject, c.content, c.cos_sim,
                       d.storage_key, d.file_name, d.page_count,
                       CASE WHEN d.storage_key IS NOT NULL THEN 1 ELSE 0 END AS eff_student_visible,
                       c.chunk_index
                FROM cand c
                JOIN kb_documents d ON d.id = c.document_id
                """
            )
            rows = db.execute(sql, {"qvec": vec_lit, "cand_k": cand_k}).all()
        else:
            # Fail-closed: unscoped non-root queries can only ever read GLOBAL policy docs.
            sql = text(
                """
                WITH cand AS (
                  SELECT c.id, c.document_id, c.chunk_index, c.content,
                         1 - ((c.embedding::halfvec(768)) <=> CAST(:qvec AS halfvec(768))) AS cos_sim
                  FROM kb_chunks c
                  WHERE c.embedding IS NOT NULL
                    AND c.document_id = ANY(ARRAY(
                      SELECT d2.id FROM kb_documents d2
                      WHERE d2.status = 'READY' AND d2.enable_embeddings = 1 AND d2.visibility = 'GLOBAL'
                    ))
                  ORDER BY (c.embedding::halfvec(768)) <=> CAST(:qvec AS halfvec(768))
                  LIMIT :cand_k
                )
                SELECT d.id, d.visibility, d.title, d.doc_type, d.subject, c.content, c.cos_sim,
                       d.storage_key, d.file_name, d.page_count, 0 AS eff_student_visible,
                       c.chunk_index
                FROM cand c
                JOIN kb_documents d ON d.id = c.document_id
                """
            )
            rows = db.execute(sql, {"qvec": vec_lit, "cand_k": cand_k}).all()

        candidates = [
            {
                "document_id": r[0],
                "visibility": r[1],
                "title": r[2],
                "doc_type": r[3],
                "subject": r[4],
                "content": r[5],
                "cos_sim": float(r[6] or 0.0),
                "has_source_file": bool(r[7]),
                "file_name": r[8],
                "page_count": r[9],
                "is_student_visible": bool(r[10]),
                "chunk_index": int(r[11] or 0),
            }
            for r in rows
        ]
        return _resolve_missing_page_numbers(db, _rerank_kb_candidates(candidates, query=query, top_k=top_k))

    # SQLite fallback: identical 3-tier visibility rules + reranker
    q = (
        select(KbChunk, KbDocument)
        .join(KbDocument, KbChunk.document_id == KbDocument.id)
        .where(KbDocument.status == "READY", KbDocument.enable_embeddings == 1)
    )
    if institute_id:
        inst_clause = and_(
            KbDocument.visibility == "INSTITUTE",
            KbDocument.institute_id == institute_id,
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
                    KbDocumentInstitute.institute_id == institute_id,
                )
            ),
        )
        q = q.where(or_(KbDocument.visibility == "GLOBAL", inst_clause, lib_clause))
    elif not allow_all_institutes:
        q = q.where(KbDocument.visibility == "GLOBAL")

    raw_sq = db.execute(q).all()
    grant_vis_map: Dict[str, bool] = {}
    if institute_id:
        lib_doc_ids = {
            doc.id for _c, doc in raw_sq if doc.visibility == "LIBRARY"
        }
        if lib_doc_ids:
            for did, is_vis in db.execute(
                select(KbDocumentInstitute.document_id, KbDocumentInstitute.is_student_visible).where(
                    KbDocumentInstitute.institute_id == institute_id,
                    KbDocumentInstitute.document_id.in_(list(lib_doc_ids)),
                )
            ).all():
                grant_vis_map[did] = bool(is_vis)

    candidates_sq: List[Dict[str, Any]] = []
    for chunk, doc in raw_sq:
        if not chunk.embedding:
            continue
        score = sum(a * b for a, b in zip(query_vec, chunk.embedding))
        if institute_id:
            if doc.visibility == "INSTITUTE":
                eff_vis = bool(getattr(doc, "is_student_visible", 0))
            elif doc.visibility == "LIBRARY":
                eff_vis = grant_vis_map.get(doc.id, False)
            else:
                eff_vis = False
        elif allow_all_institutes:
            eff_vis = bool(doc.storage_key)
        else:
            eff_vis = False

        candidates_sq.append({
            "document_id": doc.id,
            "visibility": doc.visibility,
            "title": doc.title,
            "doc_type": doc.doc_type,
            "subject": doc.subject,
            "content": chunk.content,
            "cos_sim": float(score),
            "has_source_file": bool(doc.storage_key),
            "file_name": doc.file_name,
            "page_count": doc.page_count,
            "is_student_visible": eff_vis,
            "chunk_index": int(chunk.chunk_index or 0),
        })
    candidates_sq.sort(key=lambda x: x["cos_sim"], reverse=True)
    return _resolve_missing_page_numbers(db, _rerank_kb_candidates(candidates_sq[:cand_k], query=query, top_k=top_k))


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


def _extract_last_pdf_page(content: Optional[str]) -> Optional[int]:
    if not content:
        return None
    matches = _PAGE_RE.findall(content)
    if not matches:
        return None
    try:
        return int(matches[-1])
    except Exception:
        return None


def _resolve_missing_page_numbers(db: Session, hits: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Recover PDF `[Page N]` for mid-page chunks by inspecting up to 8 preceding chunks."""
    for hit in hits:
        if hit.get("page_number") is not None:
            continue
        doc_id = hit.get("document_id")
        chunk_idx = int(hit.get("chunk_index") or 0)
        if not doc_id or chunk_idx <= 0:
            continue
        prev_rows = db.scalars(
            select(KbChunk.content)
            .where(
                KbChunk.document_id == doc_id,
                KbChunk.chunk_index < chunk_idx,
                KbChunk.chunk_index >= max(0, chunk_idx - 8),
            )
            .order_by(KbChunk.chunk_index.desc())
        ).all()
        for prev_content in prev_rows:
            recovered = _extract_last_pdf_page(prev_content)
            if recovered is not None:
                hit["page_number"] = recovered
                break
    return hits


def search_textbook_chunks(
    db: Session,
    query_vec: Optional[List[float]],
    subject: Optional[str] = None,
    top_k: int = 3,
    institute_id: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Institute-isolated semantic lookup across doc_type='TEXTBOOK' (INSTITUTE + granted LIBRARY)."""
    if not query_vec or not institute_id:
        return []
    norm_subj = _normalize_subject_filter(subject)
    dialect = db.bind.dialect.name if db.bind else "sqlite"

    if dialect == "postgresql":
        vec_lit = "[" + ",".join(f"{float(x):.6f}" for x in query_vec) + "]"
        db.execute(text("SET LOCAL hnsw.iterative_scan = 'relaxed_order'; SET LOCAL hnsw.ef_search = 64;"))
        subj_filter = "AND LOWER(COALESCE(d2.subject, '')) LIKE :subj_like" if norm_subj else ""
        scope_filter = (
            "AND ("
            "(d2.visibility = 'INSTITUTE' AND d2.institute_id = :inst_id) "
            "OR (d2.visibility = 'LIBRARY' AND EXISTS ("
            "SELECT 1 FROM kb_document_institutes g "
            "WHERE g.document_id = d2.id AND g.institute_id = :inst_id))"
            ")"
        )

        sql = text(
            f"""
            WITH cand AS (
              SELECT c.id, c.document_id, c.chunk_index, c.content,
                     1 - ((c.embedding::halfvec(768)) <=> CAST(:qvec AS halfvec(768))) AS score
              FROM kb_chunks c
              WHERE c.embedding IS NOT NULL
                AND c.document_id = ANY(ARRAY(
                  SELECT d2.id FROM kb_documents d2
                  WHERE d2.doc_type = 'TEXTBOOK' AND d2.status = 'READY'
                    {scope_filter} {subj_filter}
                ))
              ORDER BY (c.embedding::halfvec(768)) <=> CAST(:qvec AS halfvec(768))
              LIMIT :k
            )
            SELECT d.title, d.subject, c.chunk_index, c.content, c.score, d.visibility
            FROM cand c
            JOIN kb_documents d ON d.id = c.document_id
            ORDER BY c.score DESC
            """
        )
        params: Dict[str, Any] = {"qvec": vec_lit, "k": top_k, "inst_id": institute_id}
        if norm_subj:
            params["subj_like"] = f"%{norm_subj}%"
        rows = db.execute(sql, params).all()
        if not rows and norm_subj:
            # Retry without subject filter within the exact same institute visibility scope
            sql_all = text(
                f"""
                WITH cand AS (
                  SELECT c.id, c.document_id, c.chunk_index, c.content,
                         1 - ((c.embedding::halfvec(768)) <=> CAST(:qvec AS halfvec(768))) AS score
                  FROM kb_chunks c
                  WHERE c.embedding IS NOT NULL
                    AND c.document_id = ANY(ARRAY(
                      SELECT d2.id FROM kb_documents d2
                      WHERE d2.doc_type = 'TEXTBOOK' AND d2.status = 'READY'
                        {scope_filter}
                    ))
                  ORDER BY (c.embedding::halfvec(768)) <=> CAST(:qvec AS halfvec(768))
                  LIMIT :k
                )
                SELECT d.title, d.subject, c.chunk_index, c.content, c.score, d.visibility
                FROM cand c
                JOIN kb_documents d ON d.id = c.document_id
                ORDER BY c.score DESC
                """
            )
            rows = db.execute(sql_all, {"qvec": vec_lit, "k": top_k, "inst_id": institute_id}).all()
        return [
            {
                "title": r[0],
                "subject": r[1],
                "chunk_index": int(r[2] or 0),
                "content": r[3],
                "score": round(float(r[4] or 0.0), 4),
                "page_number": _extract_pdf_page(r[3]),
                "visibility": r[5],
            }
            for r in rows
        ]

    q = (
        select(KbChunk, KbDocument)
        .join(KbDocument, KbChunk.document_id == KbDocument.id)
        .where(
            KbDocument.doc_type == "TEXTBOOK",
            KbDocument.status == "READY",
            or_(
                and_(
                    KbDocument.visibility == "INSTITUTE",
                    KbDocument.institute_id == institute_id,
                ),
                and_(
                    KbDocument.visibility == "LIBRARY",
                    exists(
                        select(KbDocumentInstitute.document_id).where(
                            KbDocumentInstitute.document_id == KbDocument.id,
                            KbDocumentInstitute.institute_id == institute_id,
                        )
                    ),
                ),
            ),
        )
    )

    all_rows = db.execute(q).all()
    scored: List[Dict[str, Any]] = []
    for chunk, doc in all_rows:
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
            "visibility": doc.visibility,
        })
    if not scored and norm_subj:
        for chunk, doc in all_rows:
            if not chunk.embedding:
                continue
            score = sum(a * b for a, b in zip(query_vec, chunk.embedding))
            scored.append({
                "title": doc.title,
                "subject": doc.subject,
                "chunk_index": int(chunk.chunk_index or 0),
                "content": chunk.content,
                "score": round(float(score), 4),
                "page_number": _extract_pdf_page(chunk.content),
                "visibility": doc.visibility,
            })
    scored.sort(key=lambda x: x["score"], reverse=True)
    return scored[:top_k]
