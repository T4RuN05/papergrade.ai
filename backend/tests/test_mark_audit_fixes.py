"""Regression tests for the defects found in the live Mark session audit.

Local SQLite only; nothing here touches the production database.
"""

import json
import time
from contextlib import contextmanager
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.app.db.base import Base
from backend.app.chat import orchestrator
from backend.app.chat.context import (
    _get_staff_revaluation_summary,
    _get_student_full_profile,
)
from backend.app.chat.orchestrator import ChatOrchestrator, _build_prompt_payload
from backend.app.db.models import (
    Answer,
    ApiUsageEvent,
    Batch,
    Branch,
    Exam,
    ExamAnalyticsSnapshot,
    Institute,
    RevaluationRequest,
    RubricVersion,
    Student,
    Submission,
)
from backend.app.services.analytics_service import get_branch_analytics


@pytest.fixture()
def session_factory():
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


@pytest.fixture()
def db_session(session_factory):
    with session_factory() as db:
        yield db


def _seed_branch(db):
    db.add(Institute(id="inst_x", name="Test Institute", code="TX"))
    db.add(
        Branch(
            id="br_x",
            institute_id="inst_x",
            name="Branch X",
            code="BX",
            city="Pune",
            last_roll_sequence=0,
        )
    )
    db.add(Batch(id="batch_x", branch_id="br_x", name="Batch A", academic_year="2026"))
    db.add(
        Student(
            id="stu_ok",
            batch_id="batch_x",
            student_id_num="1",
            roll_number="R1",
            full_name="Aarav",
        )
    )
    db.add(
        Student(
            id="stu_drop",
            batch_id="batch_x",
            student_id_num="2",
            roll_number="R2",
            full_name="Ishaan",
        )
    )
    # exam_new is the later paper even though it is inserted first.
    db.add(
        Exam(
            id="exam_new",
            institute_id="inst_x",
            branch_id="br_x",
            title="Test 2",
            subject="Physics",
            total_marks=100.0,
            is_published=1,
            published_at="2026-12-05T10:00:00+00:00",
        )
    )
    db.add(
        Exam(
            id="exam_old",
            institute_id="inst_x",
            branch_id="br_x",
            title="Test 1",
            subject="Physics",
            total_marks=100.0,
            is_published=1,
            published_at="2026-11-01T10:00:00+00:00",
        )
    )
    for exam_id in ("exam_new", "exam_old"):
        db.add(
            ExamAnalyticsSnapshot(
                id=f"snap_{exam_id}",
                exam_id=exam_id,
                institute_id="inst_x",
                branch_id="br_x",
                scope_key="ALL",
                enrolled_count=2,
                submitted_count=2,
                mean_pct=50.0,
                median_pct=50.0,
                std_dev_pct=10.0,
                pass_pct=50.0,
                score_bands_json=json.dumps({"lt40": 1, "40_60": 1, "60_80": 0, "80_plus": 0}),
                question_stats_json="[]",
                criterion_stats_json="[]",
                integrity_stats_json="{}",
                data_hash="h",
                computed_at="2026-12-06T00:00:00+00:00",
            )
        )

    def sub(sid, student, name, marks, exam):
        db.add(
            Submission(
                id=sid,
                exam_id=exam,
                batch_id="batch_x",
                student_id=student,
                student_name=name,
                roll_number=name,
                original_file_path="p.pdf",
                canonical_pdf_path="c.pdf",
                status="COMPLETED",
                total_awarded_marks=marks,
                max_marks=100.0,
                percentage=marks,
            )
        )

    # Inserted newest paper first, so row order is not exam order.
    sub("sub_ok_new", "stu_ok", "R1", 62.0, "exam_new")
    sub("sub_ok_old", "stu_ok", "R1", 30.0, "exam_old")
    sub("sub_drop_new", "stu_drop", "R2", 50.0, "exam_new")
    sub("sub_drop_old", "stu_drop", "R2", 70.0, "exam_old")
    db.commit()


def test_at_risk_drop_is_measured_in_exam_order(db_session):
    _seed_branch(db_session)
    payload = get_branch_analytics(db_session, "inst_x", "br_x")
    at_risk = {row["full_name"]: row for row in payload["at_risk_students"]}

    # Aarav went 30 -> 62 in exam order: an improvement, never a 10-point drop,
    # even though the unordered row order makes it look like a fall.
    assert "Aarav" not in at_risk

    # Ishaan went 70 -> 50: a real drop, reported with its size and reason.
    assert at_risk["Ishaan"]["trend_delta_pp"] == -20.0
    assert at_risk["Ishaan"]["reason"] == "10-point drop across exams"
    assert at_risk["Ishaan"]["exams_count"] == 2


def _submission_block(prompt: str) -> tuple[str, str]:
    """Split the submission JSON away from any trailing budget note."""
    start = prompt.index("RECENT_PUBLISHED_SUBMISSIONS_AND_QUESTIONS:\n") + len(
        "RECENT_PUBLISHED_SUBMISSIONS_AND_QUESTIONS:\n"
    )
    end = prompt.index("\n\nKNOWLEDGE_BASE_EXCERPTS:")
    block = prompt[start:end]
    body, _, note = block.partition("\n(")
    return body, note


def test_prompt_keeps_every_submission_readable():
    """Six detailed papers must never arrive as half a JSON object."""
    submissions = [
        {
            "submission_id": f"sub_{i}",
            "exam_title": f"Test {i}",
            "subject": "Physics",
            "awarded_marks": 40.0 + i,
            "max_marks": 100.0,
            "percentage": 40.0 + i,
            "graded_at": f"2026-11-0{i + 1}T00:00:00+00:00",
            "questions": [
                {
                    "question_id": f"Q{n}",
                    "awarded_marks": 0.5,
                    "max_marks": 4.0,
                    "rationale": "Long rubric explanation. " * 12,
                    "lost_criteria": ["FAIL | QUOTE: " + ("criterion detail " * 20)] * 4,
                }
                for n in range(1, 7)
            ],
        }
        for i in range(1, 7)
    ]
    prompt = _build_prompt_payload(
        "STUDENT",
        {"student_profile": {}, "analytics": {}, "recent_published_submissions": submissions},
        [],
        "compare my last six papers",
    )
    body, note = _submission_block(prompt)
    parsed = json.loads(body)  # a mid-object cut would raise here
    assert len(parsed) == 6
    assert [s["exam_title"] for s in parsed] == [f"Test {i}" for i in range(1, 7)]
    # Every question survives with its mark numbers.
    assert parsed[5]["questions"][0]["max_marks"] == 4.0
    assert "prompt budget" not in note


def test_staff_prompt_carries_revaluation_summary():
    ctx = {
        "analytics": {},
        "revaluation_summary": {
            "total": 3,
            "by_status": {"SUBMITTED": 2, "RESOLVED": 1},
            "recent": [],
        },
    }
    prompt = _build_prompt_payload(
        "BRANCH_MANAGER", ctx, [], "how many revaluations are pending"
    )
    block = prompt.split("REVALUATION_SUMMARY:\n")[1].split("\n\n")[0]
    assert json.loads(block)["by_status"]["SUBMITTED"] == 2


def test_staff_revaluation_summary_is_branch_scoped(db_session):
    _seed_branch(db_session)
    db_session.add(
        RevaluationRequest(
            id="reval_1",
            submission_id="sub_ok_new",
            student_id="stu_ok",
            exam_id="exam_new",
            status="SUBMITTED",
            question_ids_json="[]",
            student_reason="please recheck Q2",
            requested_at="2026-12-06T00:00:00+00:00",
            expires_at="2026-12-20T00:00:00+00:00",
        )
    )
    db_session.commit()

    summary = _get_staff_revaluation_summary(db_session, "inst_x", branch_id="br_x")
    assert summary["total"] == 1
    assert summary["by_status"] == {"SUBMITTED": 1}
    assert summary["recent"][0]["exam_title"] == "Test 2"
    # Another branch must not see this case.
    assert _get_staff_revaluation_summary(db_session, "inst_x", branch_id="br_other")["total"] == 0


def test_question_wording_reaches_the_context(db_session):
    _seed_branch(db_session)
    db_session.get(Submission, "sub_ok_new").publication_status = "PUBLISHED"
    db_session.add(
        RubricVersion(
            id="rv_1",
            exam_id="exam_new",
            version_num=1,
            is_approved=1,
            rubric_data=json.dumps(
                {
                    "questions": [
                        {
                            "question_id": "Q2",
                            "subquestion_id": "1",
                            "question_text": "Explain why the rod stays in equilibrium.",
                            "max_marks": 4,
                        }
                    ]
                }
            ),
        )
    )
    db_session.add(
        Answer(
            id="ans_1",
            submission_id="sub_ok_new",
            question_id="Q2",
            subquestion_id="1",
            max_marks=4.0,
            awarded_marks=3.5,
            extracted_text="The torques balance because the pivot is at the centre.",
            grading_rationale="Correct reasoning, one diagram missing.",
        )
    )
    db_session.commit()

    profile = _get_student_full_profile(db_session, "stu_ok")
    questions = profile["recent_published_submissions"][0]["questions"]
    question = next(q for q in questions if q["question_id"] == "Q2")
    assert question["question_text"] == "Explain why the rod stays in equilibrium."
    assert question["awarded_marks"] == 3.5
    # The raw transcription must stay out of chat (see test_mark_directives).
    assert "student_answer" not in question


def test_unknown_submission_id_is_flagged_to_the_model():
    ctx = {
        "student_profile": {},
        "analytics": {},
        "recent_published_submissions": [{"submission_id": "sub_known0001"}],
    }
    unknown = _build_prompt_payload("STUDENT", ctx, [], "what did I score on sub_deadbeef99")
    assert "NOT_FOUND_IN_RECORDS: sub_deadbeef99" in unknown

    known = _build_prompt_payload("STUDENT", ctx, [], "what did I score on sub_known0001")
    assert "NOT_FOUND_IN_RECORDS" not in known


def test_outage_turn_is_recorded_as_failure_with_real_duration(
    monkeypatch, session_factory
):
    Session = session_factory

    @contextmanager
    def _session():
        db = Session()
        try:
            yield db
            db.commit()
        finally:
            db.close()

    class _EmptyClient:
        def __init__(self, *args, **kwargs):
            self.models = self

        def generate_content(self, **kwargs):
            time.sleep(0.02)
            return SimpleNamespace(text="", function_calls=None, usage_metadata=None)

    monkeypatch.setattr(orchestrator, "get_chat_session", _session)
    monkeypatch.setattr(
        orchestrator,
        "build_role_context",
        lambda db, cu, student_id=None, branch_id=None, query="", prior_turns=None, **kwargs: {"role": "STUDENT"},
    )
    monkeypatch.setattr(orchestrator, "embed_query", lambda query: None)
    monkeypatch.setattr(orchestrator, "get_ordered_chat_keys", lambda: ["fake-key"])
    monkeypatch.setattr(orchestrator.genai, "Client", _EmptyClient)

    user = {"sub": "usr_outage", "role": "STUDENT", "institute_id": "inst_x"}
    result = ChatOrchestrator.ask(current_user=user, query="hello there")
    assert result["reply"] == "Mark is experiencing issues at the moment, please try again later."

    with Session() as db:
        row = db.scalars(
            select(ApiUsageEvent).where(ApiUsageEvent.request_purpose == "STUDENT_CHAT")
        ).all()[-1]
    assert row.success == 0
    assert row.duration_ms >= 10
