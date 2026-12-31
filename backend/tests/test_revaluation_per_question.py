"""Regression tests for per-question revaluation resolution.

Local SQLite only; nothing here touches the production database.
"""

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.app.db.base import Base
from backend.app.db.models import (
    Answer,
    Batch,
    Branch,
    Exam,
    Institute,
    RevaluationQuestionDecision,
    RevaluationRequest,
    Student,
    Submission,
)
from backend.app.routers import revaluation as reval_router
from backend.app.routers.revaluation import (
    ResolveRevaluationRequest,
    SubmitRevaluationRequest,
    request_revaluation,
    resolve_revaluation_request,
    list_revaluation_requests,
)
from backend.app.services.revaluation_service import (
    canonical_token,
    is_fully_resolved,
    overlapping_tokens,
    question_progress,
    resolved_question_tokens,
    revaluation_window_closes_at,
    token_for_answer,
    tokens_overlap,
)
from types import SimpleNamespace
from datetime import datetime, timedelta, timezone


@pytest.fixture()
def db_session():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    with Session() as db:
        yield db
    Base.metadata.drop_all(engine)
    engine.dispose()


def _seed(db):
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
            id="stu_v",
            batch_id="batch_x",
            student_id_num="1",
            roll_number="C25-BVI-098",
            full_name="Vivin Doshi",
        )
    )
    db.add(
        Exam(
            id="exam_x",
            institute_id="inst_x",
            branch_id="br_x",
            title="11th Physics Sound",
            subject="Physics",
            total_marks=25.0,
            is_published=1,
            published_at="2026-12-06T10:00:00+00:00",
        )
    )
    db.add(
        Submission(
            id="sub_x",
            exam_id="exam_x",
            batch_id="batch_x",
            student_id="stu_v",
            student_name="Vivin Doshi",
            roll_number="C25-BVI-098",
            original_file_path="p.pdf",
            canonical_pdf_path="c.pdf",
            status="COMPLETED",
            publication_status="PUBLISHED",
            total_awarded_marks=20.0,
            max_marks=25.0,
            percentage=80.0,
        )
    )
    db.add_all([
        Answer(
            id="ans_q4",
            submission_id="sub_x",
            question_id="Q4.1",
            subquestion_id="1",
            max_marks=3.0,
            awarded_marks=1.5,
        ),
        Answer(
            id="ans_q5",
            submission_id="sub_x",
            question_id="Q5.1",
            subquestion_id="1",
            max_marks=2.0,
            awarded_marks=1.5,
        ),
        Answer(
            id="ans_q6",
            submission_id="sub_x",
            question_id="Q6",
            subquestion_id="1",
            max_marks=2.0,
            awarded_marks=1.0,
        ),
        Answer(
            id="ans_q7",
            submission_id="sub_x",
            question_id="Q7",
            subquestion_id="1",
            max_marks=2.0,
            awarded_marks=1.5,
        ),
        Answer(
            id="ans_q8",
            submission_id="sub_x",
            question_id="Q8",
            subquestion_id="1",
            max_marks=2.0,
            awarded_marks=1.0,
        ),
    ])
    db.add(
        RevaluationRequest(
            id="rev_x",
            submission_id="sub_x",
            student_id="stu_v",
            exam_id="exam_x",
            status="SUBMITTED",
            question_ids_json='["Q4", "Q5"]',
            student_reason="Q.4.1 and 5.1 have answer according to the Board class module",
            requested_at="2026-12-12T13:57:13+00:00",
            expires_at="2026-12-19T13:57:13+00:00",
        )
    )
    db.commit()


@pytest.fixture()
def quiet_notifications(monkeypatch):
    calls = {"student": [], "managers": [], "root": []}

    def fake_notify(**kwargs):
        calls["student"].append(kwargs)

    def fake_managers(**kwargs):
        calls["managers"].append(kwargs)

    def fake_root(**kwargs):
        calls["root"].append(kwargs)

    monkeypatch.setattr(reval_router, "send_notification", fake_notify)
    monkeypatch.setattr(reval_router, "notify_branch_managers", fake_managers)
    monkeypatch.setattr(reval_router, "notify_root_admins", fake_root)
    monkeypatch.setattr(reval_router, "get_branch_name", lambda db, branch: "Branch X")
    monkeypatch.setattr(reval_router.PortalStateEpochManager, "bump_user", lambda *a, **k: None)
    monkeypatch.setattr(reval_router.PortalStateEpochManager, "bump_branch", lambda *a, **k: None)
    import backend.app.services.authorization as auth

    monkeypatch.setattr(auth, "verify_staff_exam_scope", lambda *a, **k: None)
    return calls


def test_token_matching_handles_parent_and_answer_level_tokens():
    assert token_for_answer(["Q4", "Q5"], "Q4.1") == "Q4"
    assert token_for_answer(["Q4.1", "Q5.1"], "Q4.1") == "Q4.1"
    assert token_for_answer(["Q1"], "Q11") is None


def test_token_matching_handles_composite_subquestion_answers():
    assert token_for_answer(["Q1 (A.2)"], "Q1", "A.2") == "Q1 (A.2)"
    assert token_for_answer(["Q1 (A.2)"], "Q1", "Q1 (A.2)") == "Q1 (A.2)"
    assert token_for_answer(["Q1 (A.2)"], "Q1", "A.1") is None
    assert token_for_answer(["Q1 (A.2)"], "Q1", None) is None
    assert token_for_answer(["Q1"], "Q1", "A.2") == "Q1"
    assert token_for_answer(["Q1 (Q1a)"], "Q1", "a") == "Q1 (Q1a)"
    assert token_for_answer(["Q1 (a)"], "Q1 (Q1a)") == "Q1 (a)"
    assert token_for_answer(["Q8"], "Q8", "1") == "Q8"


def test_resolving_one_question_does_not_close_the_request(db_session, quiet_notifications):
    _seed(db_session)

    first = resolve_revaluation_request(
        "rev_x",
        ResolveRevaluationRequest(
            decision="MARKS_UPHELD",
            reviewer_notes="Q5 frequency unit note.",
            question_id="Q5",
        ),
        current_user={"sub": "usr_admin", "role": "BRANCH_MANAGER"},
        db=db_session,
    )
    assert first["fully_resolved"] is False
    assert first["request_status"] == "UNDER_REVIEW"
    assert first["resolved_question_count"] == 1

    req = db_session.scalar(select(RevaluationRequest).where(RevaluationRequest.id == "rev_x"))
    db_session.refresh(req)
    assert req.status == "UNDER_REVIEW"
    assert req.decision is None

    # Re-deciding the same question must fail instead of overwriting it.
    with pytest.raises(Exception):
        resolve_revaluation_request(
            "rev_x",
            ResolveRevaluationRequest(
                decision="MARKS_UPHELD",
                reviewer_notes="duplicate",
                question_id="Q5",
            ),
            current_user={"sub": "usr_admin", "role": "BRANCH_MANAGER"},
            db=db_session,
        )

    second = resolve_revaluation_request(
        "rev_x",
        ResolveRevaluationRequest(
            decision="MARKS_UPHELD",
            reviewer_notes="Progressive wave definition note.",
            question_id="Q4",
        ),
        current_user={"sub": "usr_admin", "role": "BRANCH_MANAGER"},
        db=db_session,
    )
    assert second["fully_resolved"] is True
    assert second["request_status"] == "RESOLVED"
    assert second["resolved_question_count"] == 2

    db_session.refresh(req)
    assert req.status == "RESOLVED"
    assert req.decision == "MARKS_UPHELD"
    assert "Q4: Progressive wave definition note." in (req.reviewer_notes or "")
    assert "Q5: Q5 frequency unit note." in (req.reviewer_notes or "")

    decisions = db_session.scalars(
        select(RevaluationQuestionDecision).where(
            RevaluationQuestionDecision.request_id == "rev_x"
        )
    ).all()
    assert {d.question_id for d in decisions} == {"Q4", "Q5"}


def test_list_payload_exposes_question_progress(db_session):
    _seed(db_session)
    db_session.add(
        RevaluationQuestionDecision(
            id="rqd_x",
            request_id="rev_x",
            question_id="Q4",
            decision="MARKS_UPHELD",
            reviewer_notes="Q4 reason",
            resolved_by="usr_admin",
            resolved_at="2026-12-12T14:00:00+00:00",
            created_at="2026-12-12T14:00:00+00:00",
        )
    )
    db_session.commit()

    rows = list_revaluation_requests(
        current_user={"sub": "usr_admin", "role": "ROOT_ADMIN"},
        db=db_session,
    )
    row = next(r for r in rows if r["id"] == "rev_x")
    assert row["total_question_count"] == 2
    assert row["resolved_question_count"] == 1
    assert row["fully_resolved"] is False
    assert row["question_decisions"][0]["question_id"] == "Q4"


def test_service_progress_helper():
    tokens = ["Q4", "Q5"]
    assert is_fully_resolved(tokens, []) is False
    assert question_progress(tokens, [])["resolved_questions"] == 0


def test_revaluation_window_override_reopens_closed_exam():
    published = datetime.now(timezone.utc) - timedelta(days=20)
    override = datetime.now(timezone.utc) + timedelta(days=7)
    exam = SimpleNamespace(
        published_at=published.isoformat(),
        revaluation_window_until=override.isoformat(),
    )
    assert revaluation_window_closes_at(exam) == override

    # Without the override the default 7-day window stays closed.
    exam.revaluation_window_until = None
    assert revaluation_window_closes_at(exam) == published + timedelta(days=7)


def test_revaluation_window_override_can_extend_an_open_window():
    now = datetime.now(timezone.utc)
    published = now - timedelta(days=2)
    override = now + timedelta(days=7)
    exam = SimpleNamespace(
        published_at=published.isoformat(),
        revaluation_window_until=override.isoformat(),
    )
    assert revaluation_window_closes_at(exam) == override


def test_pending_token_overlap_handles_parent_child_and_composites():
    assert tokens_overlap("Q4.1", "Q4.1") is True
    assert tokens_overlap("Q4", "Q4.1") is True
    assert tokens_overlap("Q4.1", "Q4") is True
    assert tokens_overlap("Q1", "Q10") is False
    assert tokens_overlap("Q1", "Q11.1") is False
    assert tokens_overlap("Q1 (Q1a)", "Q1 (a)") is True
    assert tokens_overlap("Q1 (a)", "Q1 (b)") is False
    assert tokens_overlap("Q1 (a)", "Q1.1") is False
    assert canonical_token("Q1 (Q1a)") == canonical_token("Q1 (a)")
    assert canonical_token("Q1 (Q1.1)") == canonical_token("Q1 (1)")


def test_pending_duplicate_question_rejected_but_other_questions_allowed(
    db_session, quiet_notifications
):
    _seed(db_session)
    exam = db_session.scalar(select(Exam).where(Exam.id == "exam_x"))
    exam.revaluation_window_until = (
        datetime.now(timezone.utc) + timedelta(days=5)
    ).isoformat()
    db_session.commit()
    student_user = {"sub": "stu_v", "role": "STUDENT"}

    # The seeded open request covers parent tokens Q4 and Q5, so child tokens
    # for those questions must be rejected instead of opening duplicates.
    for duplicate in ("Q4", "Q4.1", "Q5.2"):
        with pytest.raises(HTTPException) as exc:
            request_revaluation(
                "sub_x",
                SubmitRevaluationRequest(
                    question_ids=[duplicate],
                    student_reason="Please re-check this question.",
                ),
                current_user=student_user,
                db=db_session,
            )
        assert exc.value.status_code == 400
        assert duplicate in exc.value.detail

    # Different questions can still be requested while earlier ones are open.
    first = request_revaluation(
        "sub_x",
        SubmitRevaluationRequest(
            question_ids=["Q6.1"],
            student_reason="Please re-check Q6.1.",
        ),
        current_user=student_user,
        db=db_session,
    )
    second = request_revaluation(
        "sub_x",
        SubmitRevaluationRequest(
            question_ids=["Q7.1"],
            student_reason="Please re-check Q7.1.",
        ),
        current_user=student_user,
        db=db_session,
    )
    assert first["status"] == "success"
    assert second["status"] == "success"

    # A child token pending also blocks a later request for its parent question.
    db_session.add(
        RevaluationRequest(
            id="rev_child",
            submission_id="sub_x",
            student_id="stu_v",
            exam_id="exam_x",
            status="UNDER_REVIEW",
            question_ids_json='["Q8.1"]',
            student_reason="Pending Q8.1",
            requested_at="2026-12-12T14:00:00+00:00",
            expires_at="2026-12-19T14:00:00+00:00",
        )
    )
    db_session.commit()
    with pytest.raises(HTTPException) as exc:
        request_revaluation(
            "sub_x",
            SubmitRevaluationRequest(
                question_ids=["Q8"],
                student_reason="Please check all of Q8.",
            ),
            current_user=student_user,
            db=db_session,
        )
    assert exc.value.status_code == 400
    assert "Q8" in exc.value.detail


def _add_submission_request(
    db,
    request_id: str,
    tokens_json: str,
    status: str = "RESOLVED",
    decision: str = "MARKS_REVISED",
    decisions=(),
):
    resolved_at = (
        "2026-12-22T18:09:08+00:00" if status == "RESOLVED" else None
    )
    db.add(
        RevaluationRequest(
            id=request_id,
            submission_id="sub_x",
            student_id="stu_v",
            exam_id="exam_x",
            status=status,
            decision=decision if status == "RESOLVED" else None,
            question_ids_json=tokens_json,
            student_reason="Earlier appeal",
            requested_at="2026-12-21T10:00:00+00:00",
            expires_at="2027-01-01T10:00:00+00:00",
            resolved_at=resolved_at,
        )
    )
    db.flush()
    for index, (token, verdict) in enumerate(decisions):
        db.add(
            RevaluationQuestionDecision(
                id=f"rqd_{request_id}_{index}",
                request_id=request_id,
                question_id=token,
                decision=verdict,
                reviewer_notes=f"Faculty decision for {token}",
                resolved_by="usr_admin",
                resolved_at=f"2026-12-22T18:09:{index:02d}+00:00",
                created_at=f"2026-12-22T18:09:{index:02d}+00:00",
            )
        )
    db.commit()


def test_resolved_and_legacy_finalized_questions_are_locked(
    db_session, quiet_notifications
):
    _seed(db_session)
    exam = db_session.scalar(select(Exam).where(Exam.id == "exam_x"))
    exam.revaluation_window_until = (
        datetime.now(timezone.utc) + timedelta(days=5)
    ).isoformat()
    db_session.commit()

    # Production-style finalized records: per-question decisions, upheld,
    # composite legacy request tokens, legacy underscore tokens, and an old
    # RESOLVED request that predates decision rows entirely.
    _add_submission_request(
        db_session,
        "rev_resolved_q6",
        '["Q6.1"]',
        decisions=[("Q6.1", "MARKS_REVISED")],
    )
    _add_submission_request(
        db_session,
        "rev_upheld_q7",
        '["Q7_2"]',
        decision="MARKS_UPHELD",
        decisions=[("Q7_2", "MARKS_UPHELD")],
    )
    _add_submission_request(
        db_session,
        "rev_composite_q1",
        '["Q1 (A.2)"]',
        decisions=[("Q1 (A.2)", "MARKS_REVISED")],
    )
    _add_submission_request(
        db_session,
        "rev_legacy_q17",
        '["Q17"]',
        decision="MARKS_REVISED",
        decisions=[],
    )
    _add_submission_request(
        db_session,
        "rev_partial_q9",
        '["Q9.1", "Q9.2"]',
        status="UNDER_REVIEW",
        decisions=[("Q9.1", "MARKS_UPHELD")],
    )

    student_user = {"sub": "stu_v", "role": "STUDENT"}
    locked_attempts = [
        "Q6.1",
        "Q7_2 (2)",
        "Q1",
        "Q1 (A.2)",
        "Q17",
        "Q9.1",
    ]
    for token in locked_attempts:
        with pytest.raises(HTTPException) as exc:
            request_revaluation(
                "sub_x",
                SubmitRevaluationRequest(
                    question_ids=[token],
                    student_reason="Please re-check this resolved question.",
                ),
                current_user=student_user,
                db=db_session,
            )
        assert exc.value.status_code == 400
        assert token in exc.value.detail
        assert "already resolved" in exc.value.detail.lower()

    # With seeded rev_x (Q4, Q5) + 6 test tokens = 8 already used, challenging Q8.1 hits the 8-question cap.
    with pytest.raises(HTTPException) as cap_exc:
        request_revaluation(
            "sub_x",
            SubmitRevaluationRequest(
                question_ids=["Q8.1"],
                student_reason="Please review Q8.1.",
            ),
            current_user=student_user,
            db=db_session,
        )
    assert cap_exc.value.status_code == 400
    assert "at most 8 questions per exam" in cap_exc.value.detail

    # Removing rev_x drops the total to 6, so a different, neither pending nor finalized question is allowed.
    seeded_rev = db_session.scalar(select(RevaluationRequest).where(RevaluationRequest.id == "rev_x"))
    db_session.delete(seeded_rev)
    db_session.commit()

    allowed = request_revaluation(
        "sub_x",
        SubmitRevaluationRequest(
            question_ids=["Q8.1"],
            student_reason="Please review Q8.1.",
        ),
        current_user=student_user,
        db=db_session,
    )
    assert allowed["status"] == "success"

    # Legacy RESOLVED requests with no decision rows still lock their tokens,
    # while partially resolved requests lock only decided questions.
    tokens = resolved_question_tokens([
        {
            "id": "legacy_only",
            "status": "RESOLVED",
            "question_ids_json": '["Q17"]',
            "question_decisions": [],
        },
        {
            "id": "partial_only",
            "status": "UNDER_REVIEW",
            "question_ids_json": '["Q9.1", "Q9.2"]',
            "question_decisions": [{"question_id": "Q9.1"}],
        },
    ])
    assert set(tokens) == {"Q17", "Q9.1"}
    assert overlapping_tokens(["Q9"], tokens) == ["Q9"]
    assert overlapping_tokens(["Q9.2"], tokens) == []


def test_token_canonicalization_unifies_legacy_composites_and_suffixes():
    assert canonical_token("Q1(A)(1)") == canonical_token("Q1(A)(1) (1)")
    assert canonical_token("Q1 (A.2)") == canonical_token("Q1.A.2")
    assert canonical_token("Q7 (2)") == canonical_token("Q7_2")
    assert canonical_token("Q7.2") == canonical_token("Q7_2")
    assert tokens_overlap("Q1#1", "Q1#2") is False
    assert tokens_overlap("Q1", "Q1#1") is True
    assert canonical_token("Q1#1") != canonical_token("Q1#2")
    assert token_for_answer(["Q3_2"], "Q3", "2") == "Q3_2"
    assert token_for_answer(["Q1(A)(1) (1)"], "Q1(A)(1)", "(1)") == "Q1(A)(1) (1)"


def test_request_rejects_unknown_tokens_and_dedupes_equivalent_forms(
    db_session, quiet_notifications
):
    _seed(db_session)
    exam = db_session.scalar(select(Exam).where(Exam.id == "exam_x"))
    exam.revaluation_window_until = (
        datetime.now(timezone.utc) + timedelta(days=5)
    ).isoformat()
    db_session.commit()
    student_user = {"sub": "stu_v", "role": "STUDENT"}

    with pytest.raises(HTTPException) as exc:
        request_revaluation(
            "sub_x",
            SubmitRevaluationRequest(
                question_ids=["Q99.3"],
                student_reason="Please check this arbitrary question.",
            ),
            current_user=student_user,
            db=db_session,
        )
    assert exc.value.status_code == 400
    assert "does not belong to this submission" in exc.value.detail

    result = request_revaluation(
        "sub_x",
        SubmitRevaluationRequest(
            question_ids=["Q6.1", "Q6 (1)"],
            student_reason="Please check Q6.1.",
        ),
        current_user=student_user,
        db=db_session,
    )
    stored = db_session.scalar(
        select(RevaluationRequest).where(RevaluationRequest.id == result["request_id"])
    )
    assert stored.question_ids_json == '["Q6.1"]'


def test_resolve_guard_blocks_question_finalized_on_another_request(
    db_session, quiet_notifications
):
    _seed(db_session)
    _add_submission_request(
        db_session,
        "rev_other_resolved",
        '["Q4.1"]',
        decisions=[("Q4.1", "MARKS_REVISED")],
    )
    _add_submission_request(
        db_session,
        "rev_other_legacy",
        '["Q5.1"]',
        decision="MARKS_REVISED",
        decisions=[],
    )
    manager = {"sub": "usr_admin", "role": "BRANCH_MANAGER"}

    for token in ("Q4", "Q5"):
        with pytest.raises(HTTPException) as exc:
            resolve_revaluation_request(
                "rev_x",
                ResolveRevaluationRequest(
                    decision="MARKS_UPHELD",
                    reviewer_notes="Trying to overwrite.",
                    question_id=token,
                ),
                current_user=manager,
                db=db_session,
            )
        assert exc.value.status_code == 400
        assert "already been resolved" in exc.value.detail

    remaining = db_session.scalars(
        select(RevaluationQuestionDecision).where(
            RevaluationQuestionDecision.request_id == "rev_x"
        )
    ).all()
    assert remaining == []


def test_grading_prefers_finalized_verdict_over_newer_open_request(
    db_session, monkeypatch
):
    _seed(db_session)
    _add_submission_request(
        db_session,
        "rev_resolved_q6",
        '["Q6.1"]',
        decisions=[("Q6.1", "MARKS_REVISED")],
    )
    db_session.add(
        RevaluationRequest(
            id="rev_open_q6",
            submission_id="sub_x",
            student_id="stu_v",
            exam_id="exam_x",
            status="SUBMITTED",
            question_ids_json='["Q6.1"]',
            student_reason="Newer duplicate open request",
            requested_at="2027-01-01T10:00:00+00:00",
            expires_at="2027-01-08T10:00:00+00:00",
        )
    )
    db_session.commit()

    import backend.app.services.grading_service as grading_module

    Session = sessionmaker(bind=db_session.get_bind(), autoflush=False, expire_on_commit=False)

    class _SessionCtx:
        def __enter__(self):
            self.db = Session()
            return self.db

        def __exit__(self, *args):
            self.db.close()

    monkeypatch.setattr(grading_module, "get_session", lambda: _SessionCtx())

    details = grading_module.grading_service.get_submission_details("sub_x")
    answer = next(a for a in details["answers"] if a["id"] == "ans_q6")
    assert answer["revaluation"]["id"] == "rev_resolved_q6"
    assert answer["revaluation"]["decision"] == "MARKS_REVISED"
    assert answer["revaluation"]["status"] == "RESOLVED"
    q6_row = next(r for r in details["revaluation_requests"] if r["id"] == "rev_resolved_q6")
    assert q6_row["resolved_question_count"] == 1
    assert q6_row["fully_resolved"] is True


def test_preferred_revaluation_request_prefers_finalized_over_newer_open():
    from backend.app.services.revaluation_service import (
        select_preferred_revaluation_requests,
    )

    open_newer = SimpleNamespace(
        id="rev_open", submission_id="sub_x", status="SUBMITTED"
    )
    resolved_older = SimpleNamespace(
        id="rev_done", submission_id="sub_x", status="RESOLVED"
    )
    selected = select_preferred_revaluation_requests([open_newer, resolved_older], {})
    assert [r.id for r in selected] == ["rev_done"]

    open_with_decision = SimpleNamespace(
        id="rev_partial", submission_id="sub_y", status="UNDER_REVIEW"
    )
    newer_open = SimpleNamespace(
        id="rev_new", submission_id="sub_y", status="SUBMITTED"
    )
    selected = select_preferred_revaluation_requests(
        [newer_open, open_with_decision],
        {"rev_partial": [SimpleNamespace(question_id="Q1")]},
    )
    assert [r.id for r in selected] == ["rev_partial"]
