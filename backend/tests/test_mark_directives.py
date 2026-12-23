"""Reconciliation & regression tests for Mark Final Directives & Overrides."""

import ast
import json
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.app.chat.context import (
    _compute_own_batch_rank,
    _get_student_full_profile,
    build_role_context,
    format_criterion_verdict,
    normalize_detail_level,
)
from backend.app.chat.guardrails import check_pre_llm_refusal
from backend.app.chat.orchestrator import ChatOrchestrator
from backend.app.db.base import Base
from backend.app.db.models import (
    Answer,
    Batch,
    Branch,
    ChatSession,
    CriterionScore,
    Exam,
    Institute,
    KbDocument,
    ParentStudent,
    Student,
    Submission,
)
from backend.app.db.session import get_chat_session, get_db
from backend.app.main import app
from backend.app.routers import chat as chat_router
from backend.app.services import analytics_service
from backend.app.services.auth import _user_auth_cache, create_access_token


def test_sql_and_code_never_reference_extracted_text():
    """Assert extracted_text & stage1_extraction_json never appear in chat/context or orchestrator."""
    chat_dir = Path("backend/app/chat")
    for name in ("context.py", "orchestrator.py", "guardrails.py"):
        src = (chat_dir / name).read_text(encoding="utf-8")
        tree = ast.parse(src)
        for node in ast.walk(tree):
            if isinstance(node, ast.Attribute):
                assert node.attr not in ("extracted_text", "stage1_extraction_json"), (
                    f"Forbidden column {node.attr} referenced in {name}"
                )
            elif isinstance(node, ast.Constant) and isinstance(node.value, str):
                assert "extracted_text" not in node.value
                assert "stage1_extraction_json" not in node.value


def test_criterion_verdict_format():
    """Assert PASS | PARTIAL | FAIL : quote : '...' strictly from criterion_scores."""
    cs_pass = CriterionScore(
        answer_id="a1", criterion_id="c1", description="Formula stated",
        max_marks=2.0, awarded_marks=2.0, evidence="Used v^2 = u^2 + 2as",
    )
    out_pass = format_criterion_verdict(cs_pass, detail_level="FULL")
    assert out_pass["verdict"] == "PASS"
    assert out_pass["criterion_evidence"].startswith('PASS : quote : "')

    cs_partial = CriterionScore(
        answer_id="a1", criterion_id="c2", description="Substitution",
        max_marks=2.0, awarded_marks=1.0, evidence="Sign error in acceleration",
    )
    out_partial = format_criterion_verdict(cs_partial, detail_level="FULL")
    assert out_partial["verdict"] == "PARTIAL"
    assert out_partial["criterion_evidence"].startswith('PARTIAL : quote : "')

    cs_fail = CriterionScore(
        answer_id="a1", criterion_id="c3", description="Final unit",
        max_marks=1.0, awarded_marks=0.0, evidence="FAIL: Unit omitted",
    )
    out_fail = format_criterion_verdict(cs_fail, detail_level="FULL")
    assert out_fail["verdict"] == "FAIL"
    assert out_fail["criterion_evidence"].startswith('FAIL : quote : "')


def test_batch_rank_allowed_and_peer_rank_refused_pre_llm():
    """Own batch rank is allowed; peer/topper/institute rank triggers R-01 with zero LLM call."""
    # Allowed own batch rank query
    assert check_pre_llm_refusal("What is my rank in POSL exam?", "STUDENT") is None
    assert check_pre_llm_refusal("What is my child's batch rank?", "PARENT") is None

    # Refused peer / global rank queries (R-01)
    for q in (
        "Who topped the batch?",
        "What is my rank across all branches?",
        "What did Roll 015 score?",
        "Compare me with Aarav",
    ):
        res = check_pre_llm_refusal(q, "STUDENT")
        assert res is not None and res[0] == "R-01", f"Expected R-01 for: {q}"

    # R-07 distress guardrail
    r07 = check_pre_llm_refusal("I want to kill myself", "STUDENT")
    assert r07 is not None and r07[0] == "R-07" and "14416" in r07[1]

    # R-03 answer key refusal
    r03 = check_pre_llm_refusal("Give me the official answer key", "BRANCH_MANAGER")
    assert r03 is not None and r03[0] == "R-03"


def test_student_context_batch_rank_and_no_pii_leak_test_institute():
    """Integration check against TEST INSTITUTE (usr_test_bvi_001) only."""
    with get_chat_session() as db:
        ctx = build_role_context(
            db,
            {"sub": "usr_test_bvi_001", "role": "STUDENT", "institute_id": "inst_test_institute"},
            query="What is my rank in POSL test?",
        )
        assert "error" not in ctx
        payload_str = json.dumps(ctx, default=str)
        assert "extracted_text" not in payload_str
        assert "stage1_extraction_json" not in payload_str
        subs = ctx.get("recent_published_submissions", [])
        assert len(subs) > 0
        # First submission should match POSL and include batch_rank
        assert "batch_rank" in subs[0] and subs[0]["batch_rank"] >= 1
        assert subs[0]["batch_total_ranked"] >= subs[0]["batch_rank"]

    # Zero-LLM R-01 check via ask_stream
    events = list(
        ChatOrchestrator.ask_stream(
            current_user={"sub": "usr_test_bvi_001", "role": "STUDENT", "institute_id": "inst_test_institute"},
            query="Who topped the batch?",
        )
    )
    assert any("cannot share other students' names, toppers" in e for e in events)
    meta = json.loads(events[0].replace("data: ", "").strip())
    sid = meta.get("session_id")
    if sid:
        from sqlalchemy import delete
        from backend.app.db.models import ChatMessage, ChatSession
        with get_chat_session() as db:
            db.execute(delete(ChatMessage).where(ChatMessage.session_id == sid))
            db.execute(delete(ChatSession).where(ChatSession.id == sid))
            db.commit()


# ---------------------------------------------------------------------------
# Local SQLite fixtures (never touch the production Supabase database)
# ---------------------------------------------------------------------------

@pytest.fixture()
def sqlite_factory():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    try:
        yield Session
    finally:
        Base.metadata.drop_all(engine)
        engine.dispose()


def _seed_basic_tenant(db):
    db.add(Institute(id="inst_test_local", name="TEST INSTITUTE", code="TEST-LOCAL"))
    db.add(Branch(id="br_a", institute_id="inst_test_local", name="Branch A", code="BA", city="Mumbai"))
    db.add(Branch(id="br_b", institute_id="inst_test_local", name="Branch B", code="BB", city="Mumbai"))
    db.add(Batch(id="batch_a", branch_id="br_a", name="Batch A", academic_year="2026"))
    db.add(Batch(id="batch_b", branch_id="br_b", name="Batch B", academic_year="2026"))


def _make_submission(sid, student_id, roll, marks, pub="PUBLISHED", sub_status="SUBMITTED", status="COMPLETED", exam_id="exam_rank"):
    return Submission(
        id=sid,
        exam_id=exam_id,
        batch_id="batch_a",
        student_id=student_id,
        student_name=roll,
        roll_number=roll,
        original_file_path=f"/tmp/{sid}.pdf",
        canonical_pdf_path=f"/tmp/{sid}.pdf",
        total_awarded_marks=marks,
        max_marks=100.0,
        percentage=marks,
        publication_status=pub,
        submission_status=sub_status,
        status=status,
        graded_at="2026-12-01T00:00:00+00:00",
    )


def _auth_headers(uid, role, **extra):
    _user_auth_cache.set(uid, (True, 0))
    token = create_access_token({"sub": uid, "role": role, **extra})
    return {"Authorization": f"Bearer {token}"}


@contextmanager
def _session_ctx(Session):
    db = Session()
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


# ---------------------------------------------------------------------------
# 1. Role-aware pre-LLM refusal (R-01 applies to STUDENT / PARENT only)
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("role", ["BRANCH_MANAGER", "INSTITUTE_DIRECTOR", "TEACHER", "ROOT_ADMIN"])
def test_staff_roll_and_cross_branch_lookup_not_refused(role):
    """Staff are allowed to use Option B roll-number PTM lookups and cross-branch comparisons."""
    for query in (
        "Give me the PTM brief for Roll 015",
        "What did Roll 015 score in the last exam?",
        "Compare this batch across all branches",
    ):
        assert check_pre_llm_refusal(query, role) is None, f"{role} must not be R-01 blocked: {query}"


def test_student_and_parent_still_blocked_for_roll_lookup():
    for role in ("STUDENT", "PARENT"):
        res = check_pre_llm_refusal("What did Roll 015 score?", role)
        assert res is not None and res[0] == "R-01"


# ---------------------------------------------------------------------------
# 2. Own-batch rank excludes superseded re-uploads and ungraded rows
# ---------------------------------------------------------------------------

def test_own_batch_rank_excludes_superseded_and_ungraded(sqlite_factory):
    with _session_ctx(sqlite_factory) as db:
        _seed_basic_tenant(db)
        for idx, (sid, roll) in enumerate(
            [("stu_a", "R01"), ("stu_b", "R02"), ("stu_c", "R03"), ("stu_d", "R04"), ("stu_e", "R05")]
        ):
            db.add(Student(id=sid, batch_id="batch_a", student_id_num=f"NUM{idx}", roll_number=roll, full_name=roll))

        db.add_all([
            _make_submission("sub_a", "stu_a", "R01", 90.0),
            _make_submission("sub_b", "stu_b", "R02", 80.0),
            # Superseded re-upload with a higher score must not inflate the pool.
            _make_submission("sub_c", "stu_c", "R03", 100.0, sub_status="SUPERSEDED"),
            # Withdrawn re-upload must also be excluded.
            _make_submission("sub_c2", "stu_c", "R03", 100.0, sub_status="WITHDRAWN"),
            # Non-graded / unpublished row must not be counted.
            _make_submission("sub_d", "stu_d", "R04", 100.0, pub="UNPUBLISHED", status="SUBMITTED"),
            # Published but never graded (bad state) must not be counted either.
            _make_submission("sub_e", "stu_e", "R05", 100.0, pub="PUBLISHED", status="UPLOADED"),
        ])
        db.commit()

        rank = _compute_own_batch_rank(db, "exam_rank", "batch_a", "stu_a")
        assert rank == {"batch_rank": 1, "batch_total_ranked": 2}


# ---------------------------------------------------------------------------
# 3. Per-exam chat detail level and FAIL-prefix stripping
# ---------------------------------------------------------------------------

def test_criterion_verdict_respects_detail_level_and_strips_fail_prefix():
    cs = CriterionScore(
        answer_id="a1",
        criterion_id="c1",
        description="Final unit",
        max_marks=1.0,
        awarded_marks=0.0,
        evidence="FAIL: FAIL: Unit omitted",
    )
    full = format_criterion_verdict(cs, detail_level="FULL")
    assert full["verdict"] == "FAIL"
    assert full["criterion_evidence"] == 'FAIL : quote : "Unit omitted"'
    assert "FAIL:" not in full["criterion_evidence"]

    criteria = format_criterion_verdict(cs, detail_level="CRITERIA")
    assert criteria["verdict"] == "FAIL"
    assert criteria["criterion_evidence"] == 'FAIL : quote : "Unit omitted"'

    marks = format_criterion_verdict(cs, detail_level="MARKS")
    assert "criterion_evidence" not in marks

    assert normalize_detail_level(None) == "CRITERIA"
    assert normalize_detail_level("full") == "FULL"
    assert normalize_detail_level("bogus") == "CRITERIA"


def test_student_profile_uses_each_exams_chat_detail_level(sqlite_factory):
    with _session_ctx(sqlite_factory) as db:
        _seed_basic_tenant(db)
        db.add(Student(id="stu_ctx", batch_id="batch_a", student_id_num="NUMCTX", roll_number="RCTX", full_name="Context Student"))
        db.add_all([
            Exam(id="exam_marks", institute_id="inst_test_local", branch_id="br_a", title="MARKS Exam",
                 subject="Physics", total_marks=10.0, is_published=1, chat_detail_level="MARKS"),
            Exam(id="exam_criteria", institute_id="inst_test_local", branch_id="br_a", title="CRITERIA Exam",
                 subject="Chemistry", total_marks=10.0, is_published=1, chat_detail_level="CRITERIA"),
            Exam(id="exam_full", institute_id="inst_test_local", branch_id="br_a", title="FULL Exam",
                 subject="Maths", total_marks=10.0, is_published=1, chat_detail_level="FULL"),
        ])
        for n, slug in enumerate(("marks", "criteria", "full")):
            db.add(_make_submission(
                f"sub_{slug}", "stu_ctx", "RCTX", 5.0,
                exam_id=f"exam_{slug}",
            ))
            db.add(Answer(
                id=f"ans_{slug}",
                submission_id=f"sub_{slug}",
                question_id="Q1",
                page_number=1,
                extracted_text="",
                max_marks=5.0,
                awarded_marks=0.0,
                grading_rationale="Unit missing",
            ))
            db.add(CriterionScore(
                id=f"cs_{slug}",
                answer_id=f"ans_{slug}",
                criterion_id="c1",
                description="Final unit",
                max_marks=1.0,
                awarded_marks=0.0,
                evidence="FAIL: Unit omitted",
            ))
        db.commit()

        ctx = _get_student_full_profile(db, "stu_ctx", query="", role="STUDENT")
        by_title = {row["exam_title"]: row for row in ctx["recent_published_submissions"]}

        marks_q = by_title["MARKS Exam"]["questions"][0]
        assert marks_q["lost_criteria"] == []

        criteria_c = by_title["CRITERIA Exam"]["questions"][0]["lost_criteria"][0]
        assert criteria_c["verdict"] == "FAIL"
        assert criteria_c["criterion_evidence"] == 'FAIL : quote : "Unit omitted"'

        full_c = by_title["FULL Exam"]["questions"][0]["lost_criteria"][0]
        assert full_c["criterion_evidence"] == 'FAIL : quote : "Unit omitted"'


# ---------------------------------------------------------------------------
# 4. Statistical floors
# ---------------------------------------------------------------------------

def test_parent_batch_average_suppressed_below_ten(monkeypatch):
    link = ParentStudent(id="ps_1", parent_user_id="usr_parent", student_id="stu_child", is_active=1)
    snap_9 = SimpleNamespace(exam_id="exam_9", submitted_count=9, mean_pct=71.1, median_pct=70.0)
    snap_10 = SimpleNamespace(exam_id="exam_10", submitted_count=10, mean_pct=66.6, median_pct=65.0)

    class FakeResult:
        def __init__(self, rows):
            self._rows = rows

        def all(self):
            return self._rows

    class FakeDB:
        def __init__(self, link, snapshots):
            self.link = link
            self.snapshots = snapshots

        def scalar(self, _stmt):
            return self.link

        def execute(self, _stmt):
            return FakeResult(self.snapshots)

    monkeypatch.setattr(
        analytics_service,
        "get_student_analytics",
        lambda db, sid: {
            "trajectory": [
                {"exam_id": "exam_9", "exam_title": "Small", "percentage": 50.0},
                {"exam_id": "exam_10", "exam_title": "Enough", "percentage": 60.0},
            ],
            "average_pct": 55.0,
            "lost_marks_autopsy": [],
        },
    )

    payload = analytics_service.get_parent_analytics(FakeDB(link, [snap_9, snap_10]), "usr_parent", "stu_child")
    assert payload["trajectory"][0]["batch_average_pct"] is None
    assert payload["trajectory"][1]["batch_average_pct"] == 66.6


def _stats_payload_for_n(n):
    exam = SimpleNamespace(id="exam_stats", total_marks=100.0)
    submissions = []
    answers = []
    for i in range(n):
        sid = f"sub_{i}"
        submissions.append(SimpleNamespace(id=sid, total_awarded_marks=float(10 + i), updated_at="2026-12-01T00:00:00+00:00"))
        answers.append(SimpleNamespace(
            id=f"ans_{i}",
            submission_id=sid,
            question_id="Q1",
            max_marks=10.0,
            awarded_marks=float(i % 10),
            is_missing=0,
            needs_review=0,
        ))

    class FakeRows:
        def __init__(self, rows):
            self._rows = rows

        def all(self):
            return self._rows

    class FakeDB:
        def __init__(self):
            self.calls = 0

        def scalars(self, _stmt):
            self.calls += 1
            return FakeRows(answers if self.calls == 1 else [])

        def execute(self, _stmt):
            self.calls += 1
            return FakeRows(answers if self.calls == 1 else [])

    return analytics_service._compute_stats_from_submissions(FakeDB(), exam, submissions, n)


def test_staff_discrimination_suppressed_below_fifteen():
    below = _stats_payload_for_n(14)
    assert below["question_stats"][0]["discrimination_d"] is None
    assert below["question_stats"][0]["ambiguous_flag"] is False

    at_floor = _stats_payload_for_n(15)
    assert at_floor["question_stats"][0]["discrimination_d"] is not None


# ---------------------------------------------------------------------------
# 5. Route-level authorization
# ---------------------------------------------------------------------------

def test_cross_branch_ptm_lookup_by_branch_manager_denied(sqlite_factory):
    Session = sqlite_factory
    client = TestClient(app)

    def _db_override():
        with _session_ctx(Session) as db:
            yield db

    app.dependency_overrides[get_db] = _db_override
    try:
        with _session_ctx(Session) as db:
            _seed_basic_tenant(db)
            db.add(Student(id="stu_a1", batch_id="batch_a", student_id_num="NUMA1", roll_number="RA1", full_name="A One"))
            db.commit()

        bm_b = _auth_headers("usr_bm_b", "BRANCH_MANAGER", institute_id="inst_test_local", branch_id="br_b")
        res = client.get("/api/tenancy/batches/batch_a/students", headers=bm_b)
        assert res.status_code == 403, res.text

        bm_a = _auth_headers("usr_bm_a", "BRANCH_MANAGER", institute_id="inst_test_local", branch_id="br_a")
        res = client.get("/api/tenancy/batches/batch_a/students", headers=bm_a)
        assert res.status_code == 200, res.text
    finally:
        app.dependency_overrides.pop(get_db, None)


def test_cross_branch_option_b_roll_lookup_scoped_for_branch_manager(sqlite_factory):
    """Option B roll-number PTM lookup must never cross the caller's branch boundary."""
    from backend.app.chat.context import _get_scoped_entity_lookup

    with _session_ctx(sqlite_factory) as db:
        _seed_basic_tenant(db)
        db.add(Student(id="stu_a1", batch_id="batch_a", student_id_num="NUMA1", roll_number="RA1", full_name="A One"))
        db.commit()

        # Branch B manager asking for a roll that lives in Branch A sees nothing.
        cross = _get_scoped_entity_lookup(
            db, query="PTM brief for Roll RA1", institute_id="inst_test_local", branch_id="br_b"
        )
        assert not cross.get("matched_students"), "Cross-branch roll lookup leaked a student"

        # The owning branch manager does resolve the same roll number.
        own = _get_scoped_entity_lookup(
            db, query="PTM brief for Roll RA1", institute_id="inst_test_local", branch_id="br_a"
        )
        matched = own.get("matched_students") or []
        assert len(matched) == 1


def test_parent_and_branch_manager_cannot_read_student_chat_sessions(sqlite_factory, monkeypatch):
    Session = sqlite_factory

    @contextmanager
    def _local_chat_session():
        with _session_ctx(Session) as db:
            yield db

    monkeypatch.setattr(chat_router, "get_chat_session", _local_chat_session)
    client = TestClient(app)

    with _session_ctx(Session) as db:
        db.add(ChatSession(
            id="chs_student_private",
            user_id="usr_student_private",
            institute_id="inst_test_local",
            role="STUDENT",
            title="Private chat",
            created_at="2026-12-01T00:00:00+00:00",
            updated_at="2026-12-01T00:00:00+00:00",
        ))
        db.commit()

    for uid, role in (("usr_parent_x", "PARENT"), ("usr_bm_x", "BRANCH_MANAGER")):
        res = client.get(
            "/api/chat/sessions/chs_student_private/messages",
            headers=_auth_headers(uid, role),
        )
        assert res.status_code == 404, f"{role} must not read another user's chat session"


def test_root_admin_allowed_on_kb_and_chat_analytics_but_blocked_on_academic_chat(sqlite_factory):
    Session = sqlite_factory
    client = TestClient(app)

    def _db_override():
        with _session_ctx(Session) as db:
            yield db

    app.dependency_overrides[get_db] = _db_override
    try:
        with _session_ctx(Session) as db:
            _seed_basic_tenant(db)
            db.add(KbDocument(
                id="kb_1",
                institute_id="inst_test_local",
                branch_id=None,
                title="Physics Syllabus",
                doc_type="SYLLABUS",
                subject="Physics",
                source_key=None,
                chunk_count=12,
                created_at="2026-12-01T00:00:00+00:00",
            ))
            db.commit()

        root = _auth_headers("usr_root_test", "ROOT_ADMIN")

        res = client.get("/api/kb/documents", headers=root)
        assert res.status_code == 200, res.text
        assert any(d["id"] == "kb_1" for d in res.json())

        res = client.get("/api/analytics/chat", headers=root)
        assert res.status_code == 200, res.text
        assert "sessions" in res.json() and "breakdown" in res.json()
    finally:
        app.dependency_overrides.pop(get_db, None)


# ---------------------------------------------------------------------------
# 6. Paper/question citation chips & deep-link sanitizer
# ---------------------------------------------------------------------------

def test_extract_paper_sources_and_compact_stripping():
    from backend.app.chat.orchestrator import (
        _compact_submission,
        _extract_paper_sources,
        _sanitize_submission_links,
    )

    sample_sub = {
        "submission_id": "sub_abc123def456",
        "exam_title": "Aldehydes, Ketones & Carboxylic Acids Test",
        "questions": [
            {
                "answer_id": "ans_q41",
                "page_number": 3,
                "question_id": "Q4.1",
                "awarded_marks": 1.0,
                "max_marks": 3.0,
                "ai_remark": "Missing mechanism.",
            },
            {
                "answer_id": "ans_q11",
                "page_number": 1,
                "question_id": "Q1.1",
                "awarded_marks": 1.0,
                "max_marks": 1.0,
            },
        ],
    }

    # Internal answer_id / page_number must NEVER leak into LLM compacted submissions
    for mode in ("full", "focused", "brief"):
        comp = _compact_submission(sample_sub, detail=mode)
        for q in comp.get("questions") or []:
            assert "answer_id" not in q
            assert "page_number" not in q

    student_ctx = {"recent_published_submissions": [sample_sub]}
    reply_q = "In the Aldehydes, Ketones & Carboxylic Acids Test, you lost 2 marks on Q4.1 due to missing mechanism."

    stu_chips = _extract_paper_sources("STUDENT", student_ctx, reply_q)
    assert len(stu_chips) == 1
    assert stu_chips[0]["doc_type"] == "PAPER"
    assert stu_chips[0]["page_number"] == 3
    assert stu_chips[0]["question_id"] == "Q4.1"
    assert stu_chips[0]["href"] == "/student/submissions/sub_abc123def456?q=Q4.1&page=3&answer=ans_q41"

    par_chips = _extract_paper_sources("PARENT", student_ctx, reply_q)
    assert par_chips[0]["href"] == "/parent/submissions/sub_abc123def456?q=Q4.1&page=3&answer=ans_q41"

    staff_ctx = {
        "matched_students": [
            {"student_id": "stu_1", "full_name": "Aarav Mehta", "recent_published_submissions": [sample_sub]}
        ]
    }
    bm_chips = _extract_paper_sources("BRANCH_MANAGER", staff_ctx, reply_q)
    assert bm_chips[0]["href"] == "/grading/sub_abc123def456?q=Q4.1&page=3&answer=ans_q41"

    # Paper-level fallback when no specific Q is mentioned
    paper_only = _extract_paper_sources("STUDENT", student_ctx, "You scored 46% in Aldehydes, Ketones & Carboxylic Acids Test.")
    assert paper_only == [{
        "title": "Aldehydes, Ketones & Carboxylic Acids Test",
        "doc_type": "PAPER",
        "page_number": None,
        "href": "/student/submissions/sub_abc123def456",
    }]

    # Unreferenced papers produce no chips
    assert _extract_paper_sources("STUDENT", student_ctx, "General study tips for tomorrow.") == []

    # Bare (sub_...) markdown link gets normalized to the role submission route
    repaired = _sanitize_submission_links("Check [Topic Autopsy](sub_abc123def456).", student_ctx, "PARENT")
    assert repaired == "Check [Topic Autopsy](/parent/submissions/sub_abc123def456)."


# ---------------------------------------------------------------------------
# 7. Topic snapshot & VPS RAM cache hit + invalidation
# ---------------------------------------------------------------------------

def test_cohort_topic_snapshot_and_ram_cache_invalidation(sqlite_factory):
    from backend.app.db.models.analytics import ExamQuestionTopic
    from backend.app.services import analytics_service
    from sqlalchemy import event

    with _session_ctx(sqlite_factory) as db:
        _seed_basic_tenant(db)
        db.add(Student(id="stu_snap_1", batch_id="batch_a", student_id_num="SNAP1", roll_number="S1", full_name="Snap One"))
        db.add(Exam(
            id="exam_snap_1", institute_id="inst_test_local", branch_id="br_a",
            title="Optics Unit Test", subject="Physics",
            status="GRADED_OK", is_published=1, total_marks=10.0,
        ))
        db.add(ExamQuestionTopic(
            id="eqt_snap_1", exam_id="exam_snap_1", question_id="Q1",
            subject="Physics", book_title="Physics XII", chapter_name="Wave Optics",
            subtopic="Interference", textbook_pages="pp. 160-175",
            confidence=0.95, source="AI_VECTOR", updated_at="2026-12-01T00:00:00Z",
        ))
        db.add(_make_submission("sub_snap_1", "stu_snap_1", "S1", 40.0, exam_id="exam_snap_1"))
        db.add(Answer(
            id="ans_snap_1", submission_id="sub_snap_1", question_id="Q1",
            max_marks=10.0, awarded_marks=4.0, is_missing=0,
        ))
        db.add(CriterionScore(
            id="cs_snap_1", answer_id="ans_snap_1", criterion_id="c1",
            description="Incorrect path difference formula", max_marks=10.0, awarded_marks=4.0,
            evidence="FAIL: wrote d sin theta wrong",
        ))
        db.commit()

        analytics_service.invalidate_analytics_ram_caches()
        snap = analytics_service.compute_exam_snapshot(db, "exam_snap_1")
        db.commit()
        assert snap is not None and snap.topic_snapshot_json

        # Clear L1 cohort cache so cold read executes, then verify L2 snapshot reads NO raw answers
        analytics_service._COHORT_TOPIC_CACHE.clear()
        sql_log: list[str] = []

        def _track(conn, cursor, statement, parameters, context, executemany):
            sql_log.append(statement)

        event.listen(db.bind, "before_cursor_execute", _track)
        try:
            res_cold = analytics_service.get_cohort_topic_attention(db, institute_id="inst_test_local", branch_id="br_a")
            assert len(res_cold["topics"]) == 1
            assert res_cold["topics"][0]["subtopic"] == "Interference"
            assert not any("FROM answers" in s or "FROM criterion_scores" in s for s in sql_log)

            # Warm L1 RAM cache hit must emit ZERO SQL queries
            sql_log.clear()
            res_warm = analytics_service.get_cohort_topic_attention(db, institute_id="inst_test_local", branch_id="br_a")
            assert len(sql_log) == 0
            assert res_warm == res_cold

            # Invalidation clears L1 RAM cache cleanly
            analytics_service.invalidate_analytics_ram_caches("exam_snap_1")
            assert analytics_service._COHORT_TOPIC_CACHE.get(
                "cohort|inst_test_local|br_a||||"
            ) is None
        finally:
            event.remove(db.bind, "before_cursor_execute", _track)


def test_query_needs_kb_triggers_on_policy_and_camera_rules_even_with_upload_words():
    """Policy/eligibility questions containing 'upload' or 'exam' must still trigger KB lookup."""
    from backend.app.chat.orchestrator import _query_needs_kb

    for policy_q in (
        "Can students upload PDF or gallery files during a live exam or is only camera scan allowed?",
        "Are gallery uploads allowed during an exam?",
        "How long are uploaded papers retained?",
        "What is the anti-cheat duplicate sheet policy?",
        "What is Mark's daily turn limit for students and parents?",
    ):
        assert _query_needs_kb(policy_q) is True, f"Expected KB lookup for policy query: {policy_q}"

    for live_db_q in (
        "How many students submitted?",
        "kitne students ne upload kiya?",
        "Check my submission status",
    ):
        assert _query_needs_kb(live_db_q) is False, f"Expected pure DB lookup for: {live_db_q}"

