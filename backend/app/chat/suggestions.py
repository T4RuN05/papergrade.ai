"""Dynamic, zero-LLM-cost (with optional 3.5 Flash Lite polish) Suggested Query Chips for Mark AI.

Assembles a role-scoped, context-aware pool of 10-16 verified chips across 4 buckets:
1. activity   - Live exam timeline (recent published exams, pending revaluations, live windows, unreviewed scripts)
2. topic      - Student / Cohort Topic Attention Radar + HSC Textbook KB chapters (grade-scoped XI vs XII)
3. visual     - Chart / table artifact discovery prompts
4. policy     - Study templates (prefill) and PaperGrade policy lookups

Guaranteed invariants:
- Never exposes unpublished exams as graded/score chips to STUDENT or PARENT.
- Never exposes peer names or institute-wide rankings to STUDENT or PARENT.
- Grade-scoped textbook chapters (Std XI vs Std XII) matching student_profile.batch_name.
- 5-minute per-user/route VPS TTL cache (zero Supabase polling, zero egress bloat).
"""

from __future__ import annotations

import logging
import re
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy import desc, func, select
from sqlalchemy.orm import Session

from backend.app.db.models import (
    Batch,
    Branch,
    ChatMessage,
    ChatSession,
    Exam,
    ParentStudent,
    RevaluationRequest,
    Student,
    Submission,
    SubmissionWindow,
)
from backend.app.services.auth import BoundedTTLCache

logger = logging.getLogger(__name__)

# 5-minute VPS RAM cache keyed by (user_id, role, route_bucket)
_SUGGESTIONS_CACHE = BoundedTTLCache(maxsize=2048, ttl=300.0)
# Shared 5-minute cache for aggregated cohort chat trends (prevents repeated DB scans)
_CHAT_TREND_CACHE = BoundedTTLCache(maxsize=512, ttl=300.0)


def invalidate_suggestions_cache() -> None:
    _SUGGESTIONS_CACHE.clear()
    _CHAT_TREND_CACHE.clear()


def _parse_iso(ts: Optional[str]) -> Optional[datetime]:
    if not ts:
        return None
    try:
        dt = datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except Exception:
        return None


def _is_recent(ts: Optional[str], days: int = 7) -> bool:
    dt = _parse_iso(ts)
    if not dt:
        return False
    return (datetime.now(timezone.utc) - dt) <= timedelta(days=days)


def _route_bucket(route: Optional[str]) -> str:
    r = (route or "").strip().lower()
    if "revaluation" in r:
        return "revaluation"
    if "analytics" in r:
        return "analytics"
    if "telemetry" in r:
        return "telemetry"
    if "/exams/" in r:
        return "exam_detail"
    if "/submissions/" in r:
        return "submission"
    return "general"


def _grade_tag_from_batch(batch_name: Optional[str]) -> Optional[str]:
    if not batch_name:
        return None
    low = batch_name.lower()
    if re.search(r"\b(?:11|11th|xi)\b", low):
        return "XI"
    if re.search(r"\b(?:12|12th|xii)\b", low):
        return "XII"
    return None


def _kb_chapters_for_grade(grade_tag: Optional[str], subjects: Optional[List[str]] = None) -> List[Dict[str, str]]:
    """Return real HSC textbook chapters from hsc_syllabus_index.json scoped by grade (XI/XII) and subject."""
    try:
        from backend.app.services.topic_tagging_service import _load_syllabus_index

        idx = _load_syllabus_index() or {}
    except Exception:
        return []

    subj_norms = {s.strip().lower() for s in (subjects or []) if s and s.strip()}
    out: List[Dict[str, str]] = []
    for book in idx.get("books") or []:
        title = str(book.get("book_title") or "")
        b_subj = str(book.get("subject") or "").strip()
        if grade_tag == "XI" and "XII" in title:
            continue
        if grade_tag == "XII" and ("XI" in title and "XII" not in title):
            continue
        if subj_norms and not any(
            s in b_subj.lower() or b_subj.lower() in s or (s.startswith("math") and b_subj.lower() == "maths")
            for s in subj_norms
        ):
            continue
        for ch in book.get("chapters") or []:
            ch_title = str(ch.get("chapter_title") or "").strip()
            if ch_title:
                out.append({"chapter": ch_title, "subject": b_subj, "book": title})
    return out


def _match_chapters_in_text(text: str, chapters: List[Dict[str, str]]) -> List[Dict[str, str]]:
    """Match official syllabus chapter names in a chat message without ever exposing raw message text."""
    low = (text or "").strip().lower()
    if not low or not chapters:
        return []
    matched: List[Dict[str, str]] = []
    seen: set = set()
    for ch in chapters:
        title = ch["chapter"]
        if title in seen:
            continue
        t_low = title.lower()
        hit = False
        if len(t_low) >= 4 and re.search(rf"\b{re.escape(t_low)}\b", low):
            hit = True
        else:
            # Handle multi-topic titles like "Aldehydes, Ketones and Carboxylic Acids"
            parts = [p.strip() for p in re.split(r"[,:]|\band\b", t_low) if len(p.strip()) >= 5]
            for part in parts:
                if re.search(rf"\b{re.escape(part)}\b", low):
                    hit = True
                    break
        if hit:
            matched.append(ch)
            seen.add(title)
    return matched


def _get_own_chat_topics(
    db: Session,
    *,
    user_id: str,
    inst_id: Optional[str],
    chapters: List[Dict[str, str]],
    limit: int = 2,
) -> List[Dict[str, str]]:
    """Return recent syllabus chapters the user themselves asked Mark about (strictly user_id-scoped)."""
    if not user_id or not chapters:
        return []
    cutoff = (datetime.now(timezone.utc) - timedelta(days=7)).isoformat()
    stmt = (
        select(ChatMessage.content, ChatSession.title)
        .join(ChatSession, ChatSession.id == ChatMessage.session_id)
        .where(
            ChatSession.user_id == user_id,
            ChatMessage.sender == "USER",
            ChatMessage.created_at >= cutoff,
        )
        .order_by(desc(ChatMessage.created_at))
        .limit(25)
    )
    if inst_id:
        stmt = stmt.where(ChatSession.institute_id == inst_id)

    results: List[Dict[str, str]] = []
    seen: set = set()
    for content, sess_title in db.execute(stmt).all():
        combined = f"{sess_title or ''} {content or ''}"
        for ch in _match_chapters_in_text(combined, chapters):
            if ch["chapter"] not in seen:
                results.append(ch)
                seen.add(ch["chapter"])
                if len(results) >= limit:
                    return results
    return results


def _get_cohort_chat_trends(
    db: Session,
    *,
    scope_key: str,
    inst_id: Optional[str],
    branch_id: Optional[str],
    batch_id: Optional[str],
    chapters: List[Dict[str, str]],
    min_distinct_users: int = 1,
    limit: int = 2,
) -> List[Dict[str, Any]]:
    """Aggregate trending syllabus chapters from recent student chats with strict tenant/branch/batch isolation."""
    if not chapters:
        return []
    cached = _CHAT_TREND_CACHE.get(scope_key)
    if cached is not None:
        return cached[:limit]

    cutoff = (datetime.now(timezone.utc) - timedelta(days=7)).isoformat()
    stmt = (
        select(ChatMessage.content, ChatSession.user_id)
        .join(ChatSession, ChatSession.id == ChatMessage.session_id)
        .where(
            ChatSession.role == "STUDENT",
            ChatMessage.sender == "USER",
            ChatMessage.created_at >= cutoff,
        )
    )
    if batch_id:
        stmt = (
            stmt.join(Student, Student.user_id == ChatSession.user_id)
            .where(Student.batch_id == batch_id)
        )
        if inst_id:
            stmt = stmt.where(ChatSession.institute_id == inst_id)
    elif branch_id:
        stmt = (
            stmt.join(Student, Student.user_id == ChatSession.user_id)
            .join(Batch, Batch.id == Student.batch_id)
            .where(Batch.branch_id == branch_id)
        )
        if inst_id:
            stmt = stmt.where(ChatSession.institute_id == inst_id)
    elif inst_id:
        stmt = stmt.where(ChatSession.institute_id == inst_id)

    rows = db.execute(stmt.order_by(desc(ChatMessage.created_at)).limit(200)).all()
    chapter_users: Dict[str, set] = {}
    chapter_mentions: Dict[str, int] = {}
    chapter_meta: Dict[str, Dict[str, str]] = {}

    for content, uid in rows:
        for ch in _match_chapters_in_text(content or "", chapters):
            key = ch["chapter"]
            chapter_meta[key] = ch
            chapter_users.setdefault(key, set()).add(uid)
            chapter_mentions[key] = chapter_mentions.get(key, 0) + 1

    ranked: List[Dict[str, Any]] = []
    for key, users in chapter_users.items():
        if len(users) < min_distinct_users:
            continue
        meta = chapter_meta[key]
        ranked.append(
            {
                "chapter": meta["chapter"],
                "subject": meta["subject"],
                "user_count": len(users),
                "mentions": chapter_mentions[key],
            }
        )
    ranked.sort(key=lambda x: (x["user_count"], x["mentions"]), reverse=True)
    _CHAT_TREND_CACHE.set(scope_key, ranked)
    return ranked[:limit]


def _chip(
    cid: str,
    label: str,
    prompt: str,
    bucket: str,
    mode: str = "send",
    priority: int = 50,
) -> Dict[str, Any]:
    return {
        "id": cid,
        "label": label,
        "prompt": prompt,
        "bucket": bucket,
        "mode": mode,
        "priority": priority,
    }


def _build_student_or_parent_pool(
    db: Session,
    *,
    user_id: str,
    role: str,
) -> List[Dict[str, Any]]:
    pool: List[Dict[str, Any]] = []
    is_parent = role == "PARENT"

    student: Optional[Student] = None
    if is_parent:
        link = db.scalar(
            select(ParentStudent)
            .where(ParentStudent.parent_user_id == user_id, ParentStudent.is_active == 1)
            .order_by(ParentStudent.created_at.asc())
            .limit(1)
        )
        if link:
            student = db.get(Student, link.student_id)
    else:
        student = db.scalar(select(Student).where(Student.user_id == user_id).limit(1))

    if not student:
        return [
            _chip("gen_help", "What can Mark do?", "What can you help me with on PaperGrade AI?", "policy", "send", 40),
            _chip("gen_reval", "Revaluation process", "How does the revaluation process work?", "policy", "send", 35),
        ]

    batch = db.get(Batch, student.batch_id) if student.batch_id else None
    branch = db.get(Branch, batch.branch_id) if batch and batch.branch_id else None
    inst_id = branch.institute_id if branch else None
    grade_tag = _grade_tag_from_batch(batch.name if batch else None)
    child_first = (student.full_name or "my child").split()[0]
    subj_pronoun = f"{child_first}'s" if is_parent else "my"
    subj_name = child_first if is_parent else "I"

    # 1. Recent published submissions (exam timeline awareness)
    pub_rows = db.execute(
        select(Submission, Exam)
        .join(Exam, Exam.id == Submission.exam_id)
        .where(
            Submission.student_id == student.id,
            Submission.publication_status == "PUBLISHED",
            Exam.is_published == 1,
        )
        .order_by(desc(Exam.published_at), desc(Submission.created_at))
        .limit(5)
    ).all()

    subjects_seen: List[str] = []
    if pub_rows:
        latest_sub, latest_ex = pub_rows[0]
        is_recent_pub = _is_recent(latest_ex.published_at, days=7)
        prio = 100 if is_recent_pub else 75
        title = latest_ex.title
        subjects_seen = list({e.subject for _, e in pub_rows if e.subject})
        pool.append(
            _chip(
                f"act_latest_exam_{latest_ex.id}",
                f"{title} review" if len(title) <= 24 else f"{title[:22]}… review",
                f"How did {subj_name} perform on {title}, and where were marks lost?",
                "activity",
                "send",
                prio,
            )
        )
        pool.append(
            _chip(
                f"act_improve_{latest_ex.id}",
                "Fix recent mistakes",
                f"Which specific questions in {title} should {subj_name} revise first?",
                "activity",
                "send",
                prio - 10,
            )
        )

    # Active revaluation request
    active_reval = db.scalar(
        select(RevaluationRequest)
        .where(RevaluationRequest.student_id == student.id)
        .order_by(desc(RevaluationRequest.requested_at))
        .limit(1)
    )
    if active_reval:
        pool.append(
            _chip(
                "act_reval_status",
                "Revaluation status",
                f"What is the latest update on {subj_pronoun} revaluation request?",
                "activity",
                "send",
                80,
            )
        )

    # Open submission window (students only)
    if not is_parent and batch:
        open_win = db.execute(
            select(SubmissionWindow, Exam)
            .join(Exam, Exam.id == SubmissionWindow.exam_id)
            .where(
                Exam.branch_id == batch.branch_id,
                SubmissionWindow.status.in_(("OPEN", "GRACE")),
                SubmissionWindow.grace_deadline_at > datetime.now(timezone.utc).isoformat(),
            )
            .limit(1)
        ).first()
        if open_win:
            _, win_ex = open_win
            pool.append(
                _chip(
                    f"act_win_{win_ex.id}",
                    f"Window: {win_ex.subject}",
                    f"Is the submission window for {win_ex.title} currently open for me?",
                    "activity",
                    "send",
                    70,
                )
            )

    # 2. Topic & Mistake Autopsy from analytics_service
    try:
        from backend.app.services.analytics_service import get_student_topic_revision

        topic_rev = get_student_topic_revision(db, student.id) or {}
        weak = topic_rev.get("needs_attention") or []
        strong = topic_rev.get("strong_areas") or []
        for idx, item in enumerate(weak[:3]):
            ch = str(item.get("chapter_name") or item.get("topic") or "").strip()
            if not ch:
                continue
            pool.append(
                _chip(
                    f"top_weak_{idx}",
                    f"Revise: {ch[:22]}",
                    f"Why were marks lost in {ch}, and which textbook pages should {subj_name} revise?",
                    "topic",
                    "send",
                    85 - idx * 5,
                )
            )
        if strong:
            s0 = strong[0]
            s_ch = str(s0.get("chapter_name") or s0.get("topic") or "").strip()
            if s_ch:
                pool.append(
                    _chip(
                        "top_strong_0",
                        f"Strong: {s_ch[:22]}",
                        f"What are {subj_pronoun} strongest chapters and high-scoring topics so far?",
                        "topic",
                        "send",
                        65,
                    )
                )
    except Exception as exc:
        logger.debug("Topic revision chips skipped for %s: %s", student.id, exc)

    # KB Textbook chapters (grade-scoped Std XI vs Std XII, spread across full syllabus)
    kb_chapters = _kb_chapters_for_grade(grade_tag, subjects_seen or None)
    all_grade_chapters = kb_chapters if not subjects_seen else _kb_chapters_for_grade(grade_tag, None)

    # 2b. Own recent chat continuation (strictly user_id-scoped)
    try:
        own_topics = _get_own_chat_topics(
            db,
            user_id=user_id,
            inst_id=inst_id,
            chapters=all_grade_chapters,
            limit=2,
        )
        for idx, ch_info in enumerate(own_topics):
            ch_name = ch_info["chapter"]
            pool.append(
                _chip(
                    f"chat_self_{idx}",
                    f"Continue: {ch_name[:19]}",
                    f"Let's continue {subj_pronoun} revision on {ch_name} ({ch_info['subject']}) with a quick recap and practice questions",
                    "topic",
                    "send",
                    88 - idx * 4,
                )
            )
    except Exception as exc:
        logger.debug("Own chat topic chips skipped for %s: %s", student.id, exc)

    # 2c. Anonymized batch chat trend (k-anonymity >= 2 distinct peers, same batch + institute only)
    if student.batch_id:
        try:
            batch_trends = _get_cohort_chat_trends(
                db,
                scope_key=f"batch|{inst_id}|{student.batch_id}",
                inst_id=inst_id,
                branch_id=None,
                batch_id=student.batch_id,
                chapters=all_grade_chapters,
                min_distinct_users=2,
                limit=2,
            )
            for idx, tr in enumerate(batch_trends):
                ch_name = tr["chapter"]
                pool.append(
                    _chip(
                        f"chat_trend_{idx}",
                        f"Trending: {ch_name[:19]}",
                        f"{ch_name} ({tr['subject']}) is trending in {subj_pronoun} batch — explain the key concepts and common exam traps",
                        "topic",
                        "send",
                        82 - idx * 4,
                    )
                )
        except Exception as exc:
            logger.debug("Batch chat trend chips skipped for %s: %s", student.id, exc)

    # Sample up to 12 chapters evenly across the full grade-scoped syllabus
    if kb_chapters:
        stride = max(1, len(kb_chapters) // 12)
        sampled_kb = kb_chapters[::stride][:12]
        for idx, ch_info in enumerate(sampled_kb):
            ch_name = ch_info["chapter"]
            is_practice = idx % 2 == 1
            pool.append(
                _chip(
                    f"kb_ch_{idx}",
                    f"Practice: {ch_name[:19]}" if is_practice else f"Study: {ch_name[:21]}",
                    (
                        f"Give me 3 HSC board-style practice questions on {ch_name} ({ch_info['subject']}) with marking steps"
                        if is_practice
                        else f"Explain key formulas and board-exam concepts from {ch_name} ({ch_info['subject']})"
                    ),
                    "topic",
                    "send" if is_practice else "prefill",
                    64 - (idx % 6) * 2,
                )
            )

    # Extra exam-specific drilldown chips when published exams exist
    if pub_rows:
        _, latest_ex = pub_rows[0]
        t_latest = latest_ex.title
        exam_extras = [
            (f"act_best_{latest_ex.id}", "Best answers", f"Which questions did {subj_name} score full marks on in {t_latest}?", "activity", "send", 62),
            (f"act_skip_{latest_ex.id}", "Unattempted Qs", f"Which questions were skipped or unattempted in {t_latest}?", "activity", "send", 60),
            (f"act_part_{latest_ex.id}", "Partial mark gaps", f"Where were half-marks lost due to missing steps or formulas in {t_latest}?", "activity", "send", 58),
            (f"vis_tbl_{latest_ex.id}", "Criteria breakdown", f"Show {subj_pronoun} question-by-question criteria breakdown table for {t_latest}", "visual", "send", 66),
            (f"act_appeal_win_{latest_ex.id}", "Can I appeal?", f"Is {t_latest} still within the 7-day revaluation appeal window?", "activity", "send", 56),
        ]
        if len(pub_rows) > 1:
            _, prev_ex = pub_rows[1]
            exam_extras.append(
                (f"act_prev_{prev_ex.id}", f"{prev_ex.title[:19]} review", f"How did {subj_name} perform on {prev_ex.title}, and what improved since then?", "activity", "send", 68)
            )
        for cid, lbl, prm, bkt, md, pr in exam_extras:
            pool.append(_chip(cid, lbl, prm, bkt, md, pr))

    # 3. Visual / Artifact discovery
    visual_rows = [
        ("vis_trend", "Score trend chart", f"Show {subj_pronoun} exam score trend chart across recent tests", 72),
        ("vis_lost_marks", "Lost marks breakdown", f"Break down {subj_pronoun} lost marks into concept gaps vs calculation slips vs skipped", 68),
        ("vis_kpi", "Parent KPI card" if is_parent else "My KPI summary", f"Show {subj_pronoun} average score, consistency, attempt rate, and accuracy KPIs", 64),
        ("vis_subjects", "Subject comparison", f"Compare {subj_pronoun} performance across Physics, Chemistry, and Maths so far", 60),
        ("vis_actions", "Home study plan" if is_parent else "Next-exam plan", f"Build a prioritized study action plan for {subj_name} based on recent mistakes", 58),
    ]
    if is_parent:
        visual_rows.append(("vis_batch_avg", "Batch standing", f"How does {child_first}'s recent score compare to the anonymized batch average?", 66))
    for cid, lbl, prm, pr in visual_rows:
        pool.append(_chip(cid, lbl, prm, "visual", "send", pr))

    # 4. Policy / Manual / Study templates
    if is_parent:
        policy_rows = [
            ("pol_par_ro", "Read-only portal", "What can I view in the Parent Portal vs what requires the student account?", "send", 52),
            ("pol_par_sib", "Switch child view", "How do I switch between siblings if multiple students are linked to my number?", "send", 48),
            ("pol_par_ret", "Retention & Drive", f"How long can I view {child_first}'s graded answer sheets on PaperGrade AI?", "send", 46),
            ("pol_par_tch", "Discuss with teacher", f"What specific points should I discuss with the branch manager about {child_first}?", "send", 54),
            ("pol_par_att", "Missed exams check", f"Has {child_first} missed any recent published tests or left questions unattempted?", "send", 50),
            ("pol_par_mark", "Mark AI guidelines", "What are Mark AI's limits and guidelines for parents?", "send", 44),
            ("pol_ask_concept", "Explain a concept…", "Explain the concept of ", "prefill", 42),
        ]
    else:
        policy_rows = [
            ("pol_reval", "Revaluation rules", "How does the 7-day revaluation appeal window work and what happens to my marks?", "send", 54),
            ("pol_retention", "Paper retention policy", "How long are my graded answer sheets kept on PaperGrade AI?", "send", 50),
            ("pol_gdrive", "Google Drive backup", "How do I link Google Drive to keep copies of my answer sheets beyond 360 days?", "send", 48),
            ("pol_upload", "Upload checklist", "How many pages and MB are allowed when capturing my answer sheet?", "send", 52),
            ("pol_cam", "Why camera-only?", "Why does PaperGrade only allow live camera capture instead of gallery uploads?", "send", 46),
            ("pol_sla", "When are results out?", "When are exam results published after I submit my answer sheet?", "send", 49),
            ("pol_parent_link", "Link parent phone", "How do I add my parent's mobile number for Parent Portal access?", "send", 45),
            ("pol_pass_reset", "Reset password help", "How does live manager approval work if I forget my password?", "send", 44),
            ("pol_mark_cap", "What can Mark do?", "What can you help me with, and what are your usage limits?", "send", 43),
            ("pol_ask_concept", "Explain a concept…", "Explain the concept of ", "prefill", 47),
        ]
    for cid, lbl, prm, md, pr in policy_rows:
        pool.append(_chip(cid, lbl, prm, "policy", md, pr))
    return pool


def _build_staff_pool(
    db: Session,
    *,
    current_user: Dict[str, Any],
    role: str,
) -> List[Dict[str, Any]]:
    pool: List[Dict[str, Any]] = []
    inst_id = current_user.get("institute_id")
    branch_id = current_user.get("branch_id") if role == "BRANCH_MANAGER" else None

    ex_stmt = select(Exam).order_by(desc(Exam.published_at), desc(Exam.created_at))
    if inst_id and role != "ROOT_ADMIN":
        ex_stmt = ex_stmt.where(Exam.institute_id == inst_id)
    if branch_id:
        ex_stmt = ex_stmt.where(Exam.branch_id == branch_id)
    recent_exams = list(db.scalars(ex_stmt.limit(5)).all())

    published_recent = [e for e in recent_exams if e.is_published == 1]
    if published_recent:
        ex0 = published_recent[0]
        prio = 100 if _is_recent(ex0.published_at, days=7) else 80
        pool.append(
            _chip(
                f"staff_ex_{ex0.id}",
                f"{ex0.title[:22]} summary",
                f"Summarize cohort performance, pass rate, and top weak topics for {ex0.title}",
                "activity",
                "send",
                prio,
            )
        )

    # Unresolved revaluations count
    rev_stmt = select(func.count(RevaluationRequest.id)).where(
        RevaluationRequest.status.in_(("SUBMITTED", "UNDER_REVIEW"))
    )
    if branch_id:
        rev_stmt = (
            rev_stmt.join(Submission, Submission.id == RevaluationRequest.submission_id)
            .join(Exam, Exam.id == Submission.exam_id)
            .where(Exam.branch_id == branch_id)
        )
    elif inst_id and role != "ROOT_ADMIN":
        rev_stmt = (
            rev_stmt.join(Submission, Submission.id == RevaluationRequest.submission_id)
            .join(Exam, Exam.id == Submission.exam_id)
            .where(Exam.institute_id == inst_id)
        )
    pending_revals = int(db.scalar(rev_stmt) or 0)
    if pending_revals > 0:
        pool.append(
            _chip(
                "staff_revals",
                f"Pending appeals ({pending_revals})",
                "List all pending revaluation appeals and which questions students challenged",
                "activity",
                "send",
                90,
            )
        )

    # Cohort Topic Attention Radar
    if inst_id:
        try:
            from backend.app.services.analytics_service import get_cohort_topic_attention

            radar = get_cohort_topic_attention(db, inst_id, branch_id=branch_id) or {}
            for idx, item in enumerate((radar.get("needs_attention") or [])[:3]):
                ch = str(item.get("chapter_name") or item.get("topic") or "").strip()
                if not ch:
                    continue
                pool.append(
                    _chip(
                        f"staff_top_{idx}",
                        f"Gap: {ch[:22]}",
                        f"Which students struggled in {ch} and what mistakes did they make?",
                        "topic",
                        "send",
                        85 - idx * 5,
                    )
                )
        except Exception as exc:
            logger.debug("Cohort topic chips skipped: %s", exc)

    # Trending student chat topics (strictly scoped to branch / institute)
    try:
        staff_scope_key = (
            "global"
            if role == "ROOT_ADMIN"
            else (f"branch|{inst_id}|{branch_id}" if branch_id else f"inst|{inst_id}")
        )
        all_chapters = _kb_chapters_for_grade(None, None)
        chat_trends = _get_cohort_chat_trends(
            db,
            scope_key=staff_scope_key,
            inst_id=None if role == "ROOT_ADMIN" else inst_id,
            branch_id=branch_id,
            batch_id=None,
            chapters=all_chapters,
            min_distinct_users=1,
            limit=2,
        )
        for idx, tr in enumerate(chat_trends):
            ch_name = tr["chapter"]
            pool.append(
                _chip(
                    f"staff_chat_trend_{idx}",
                    f"Hot doubt: {ch_name[:19]}",
                    f"Students are asking Mark about {ch_name} ({tr['subject']}) this week — what are the common doubts and exam gaps?",
                    "topic",
                    "send",
                    88 - idx * 4,
                )
            )
    except Exception as exc:
        logger.debug("Staff chat trend chips skipped: %s", exc)

    # Visual + Role-Scoped Portal Chips
    staff_rows = [
        ("staff_vis_batches", "Compare batch scores", "Compare average scores across batches in a chart", "visual", "send", 70),
        ("staff_lookup_student", "Inspect a student…", "Give me a complete performance autopsy for ", "policy", "prefill", 55),
    ]
    if published_recent:
        ex0 = published_recent[0]
        staff_rows.extend([
            (f"staff_hard_{ex0.id}", "Hardest questions", f"Which questions in {ex0.title} had the lowest average score across the cohort?", "activity", "send", 74),
            (f"staff_bands_{ex0.id}", "Score band spread", f"Show the score distribution bands (0-40%, 40-70%, 70%+) for {ex0.title}", "visual", "send", 72),
            (f"staff_rubric_{ex0.id}", "Rubric strictness", f"Which rubric criteria caused the most partial deductions in {ex0.title}?", "topic", "send", 68),
            (f"staff_tbl_{ex0.id}", "Student rank table", f"Show the student performance table for {ex0.title}", "visual", "send", 66),
        ])

    if role == "BRANCH_MANAGER":
        staff_rows.extend([
            ("bm_drafts", "Draft & grading exams", "Which exams in my branch are in draft, evaluating, or ready to publish?", "activity", "send", 78),
            ("bm_windows", "Open window check", "Are any submission windows currently open in my branch, and how many submitted?", "activity", "send", 76),
            ("bm_at_risk", "At-risk students", "List students in my branch scoring below 40% or showing a declining trend", "topic", "send", 74),
            ("bm_unverified", "Unverified criteria", "Are there any UNVERIFIED criteria flags in my branch's recent exams?", "activity", "send", 70),
            ("bm_resets", "Pending resets", "Are there any live student password reset requests waiting for my approval?", "activity", "send", 64),
            ("bm_parents", "Missing parent phones", "How many students in my branch still haven't linked a parent phone number?", "activity", "send", 62),
            ("bm_kpi", "Branch KPI card", "Show my branch's overall exam KPIs and top action items", "visual", "send", 68),
            ("bm_8pm", "8 PM grading rule", "Why does PaperGrade AI schedule batch AI grading after 8:00 PM IST?", "policy", "send", 48),
            ("bm_win_scope", "Window scope guide", "When should I use ALL STUDENTS vs UNSUBMITTED ONLY when reopening a window?", "policy", "send", 46),
            ("bm_reval_guide", "Reval desk workflow", "How do I override criteria marks and write a KaTeX audit rationale in Revaluation Desk?", "policy", "send", 44),
        ])
    elif role == "INSTITUTE_DIRECTOR":
        staff_rows.extend([
            ("dir_cmp", "Compare all branches", "Compare average scores, pass rates, and attempt rates across all branches in a chart", "visual", "send", 82),
            ("dir_kpi", "Director KPI brief", "Give me an executive brief and KPI summary across all branches", "visual", "send", 78),
            ("dir_tbl", "Branch ranking table", "Show a side-by-side performance table of every branch in my institute", "visual", "send", 74),
            ("dir_lag", "Lagging branch check", "Which branch has the lowest pass rate or highest skipped-question rate this month?", "activity", "send", 76),
            ("dir_subj", "Subject health check", "Compare institute-wide mastery across Physics, Chemistry, and Maths", "topic", "send", 72),
            ("dir_actions", "Director action plan", "What are the top 3 academic interventions recommended for my institute this week?", "topic", "send", 68),
            ("dir_reval_rate", "Appeal revision rate", "What percentage of revaluation appeals were revised vs upheld across my branches?", "activity", "send", 64),
            ("dir_parents", "Parent portal adoption", "How many parents are linked and active across each branch in my institute?", "activity", "send", 60),
            ("dir_scope", "Director vs BM scope", "What permissions and analytics are exclusive to Institute Director vs Branch Manager?", "policy", "send", 48),
            ("dir_ret", "360-day retention", "Explain PaperGrade AI's 360-day answer sheet retention and data privacy policy", "policy", "send", 44),
        ])
    elif role == "ROOT_ADMIN":
        staff_rows.extend([
            ("root_ops_status", "Active exams & queues", "Show all exams currently evaluating, drafted, or ready to publish across institutes", "activity", "send", 95),
            ("root_failed_jobs", "Stuck or failed jobs", "Are there any FAILED or PAUSED_QUOTA submissions across any institute?", "activity", "send", 86),
            ("root_open_wins", "Live submission windows", "List all currently OPEN submission windows across all institutes and branches", "activity", "send", 80),
            ("root_api_cost", "API usage & costs", "Show Gemini API usage, token consumption, and estimated cost breakdown", "visual", "send", 78),
            ("root_cost_stage", "Cost by pipeline stage", "Break down Gemini token cost by grading vs rubric generation vs Mark chat", "visual", "send", 74),
            ("root_roster", "Institute roster", "Show institute, branch, batch, and claimed student counts across the platform", "visual", "send", 72),
            ("root_staff_dir", "Staff user directory", "List all active Branch Managers and Institute Directors across institutes", "activity", "send", 66),
            ("root_bugs", "Open bug reports", "List recent student or staff technical issue reports and their status", "activity", "send", 70),
            ("root_campaigns", "Campaign delivery", "Summarize delivery status (PUSH_SENT vs SKIPPED vs FAILED) for recent notification campaigns", "activity", "send", 64),
            ("root_push", "Web-push adoption", "What percentage of students and parents have active web-push subscriptions?", "visual", "send", 60),
            ("root_banners", "Auto-banner audit", "How many students currently have active parent-phone reminder banners?", "activity", "send", 58),
            ("root_platform_radar", "Platform topic radar", "Which HSC chapters have the lowest mastery across all institutes?", "topic", "send", 68),
        ])

    for cid, lbl, prm, bkt, md, pr in staff_rows:
        pool.append(_chip(cid, lbl, prm, bkt, md, pr))
    return pool


def _select_diverse_chips(
    pool: List[Dict[str, Any]],
    *,
    route: Optional[str],
    exclude_ids: Optional[List[str]],
    seed: int,
    count: int = 4,
) -> List[Dict[str, Any]]:
    if not pool:
        return []

    rb = _route_bucket(route)
    excluded = {x.strip() for x in (exclude_ids or []) if x and x.strip()}

    def _effective_prio(chip: Dict[str, Any]) -> int:
        p = int(chip.get("priority", 50))
        cid = chip["id"]
        if rb == "revaluation" and "reval" in cid:
            p += 35
        elif rb == "analytics" and chip["bucket"] in ("topic", "visual"):
            p += 30
        elif rb == "telemetry" and "api_cost" in cid:
            p += 35
        return p

    fresh_pool = [c for c in pool if c["id"] not in excluded]
    working = fresh_pool if len(fresh_pool) >= min(count, len(pool)) else pool

    # Guarantee at least 1 performance chip on initial open (seed == 0); rotate freely on New ideas (seed > 0)
    selected: List[Dict[str, Any]] = []
    used_ids: set = set()

    if seed == 0:
        recent_perf = sorted(
            [c for c in working if c["bucket"] == "activity" and c.get("priority", 0) >= 95],
            key=_effective_prio,
            reverse=True,
        )
        if recent_perf:
            pick = recent_perf[0]
            selected.append(pick)
            used_ids.add(pick["id"])

    # Rotate bucket order and widen candidate window so New ideas surfaces genuinely diverse chips
    buckets = ["topic", "visual", "activity", "policy"]
    shift = seed % len(buckets)
    ordered_buckets = buckets[shift:] + buckets[:shift]

    for bucket_idx, bucket in enumerate(ordered_buckets):
        if len(selected) >= count:
            break
        candidates = [c for c in working if c["bucket"] == bucket and c["id"] not in used_ids]
        if not candidates:
            continue
        candidates.sort(key=_effective_prio, reverse=True)
        window = candidates[: min(12, len(candidates))]
        pick = window[(seed + bucket_idx) % len(window)]
        selected.append(pick)
        used_ids.add(pick["id"])

    # Fill remaining slots if < count
    if len(selected) < count:
        rest = sorted(
            [c for c in working if c["id"] not in used_ids],
            key=_effective_prio,
            reverse=True,
        )
        for c in rest:
            if len(selected) >= count:
                break
            selected.append(c)
            used_ids.add(c["id"])

    return selected[:count]


def get_suggested_chips(
    db: Session,
    *,
    current_user: Dict[str, Any],
    route: Optional[str] = None,
    exclude_ids: Optional[List[str]] = None,
    seed: int = 0,
    count: int = 4,
) -> Dict[str, Any]:
    """Return 3-4 personalized, rotated suggested query chips for the active user."""
    user_id = str(current_user.get("sub") or current_user.get("id") or "")
    role = str(current_user.get("role") or "STUDENT").upper()
    rb = _route_bucket(route)
    cache_key = f"pool|{user_id}|{role}"

    pool = _SUGGESTIONS_CACHE.get(cache_key)
    if pool is None:
        if role in ("STUDENT", "PARENT"):
            pool = _build_student_or_parent_pool(db, user_id=user_id, role=role)
        else:
            pool = _build_staff_pool(db, current_user=current_user, role=role)
        _SUGGESTIONS_CACHE.set(cache_key, pool)

    chips = _select_diverse_chips(
        pool,
        route=rb,
        exclude_ids=exclude_ids,
        seed=seed,
        count=count,
    )
    return {
        "chips": chips,
        "pool_size": len(pool),
    }
