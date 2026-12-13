"""Mark server-hydrated artifact cards: schemas, privacy floors, persistence, DEGRADED mode.

All fixtures are local SQLite; nothing here touches the production database.
"""

import json
from contextlib import contextmanager
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.app.chat.artifacts import (
    _DATA_MODEL,
    ARTIFACT_TYPES,
    ActionItem,
    build_artifacts,
    is_allowed_route,
    narrative_hint,
)
from backend.app.chat import orchestrator
from backend.app.chat.orchestrator import (
    ChatOrchestrator,
    _build_prompt_payload,
    _load_prior_turns,
)
from backend.app.db.base import Base
from backend.app.db.models import ChatMessage, ChatSession
from backend.app.db.session import get_chat_session
from backend.app.main import app
from backend.app.routers import chat as chat_router
from backend.app.services.auth import _user_auth_cache, create_access_token


# ---------------------------------------------------------------------------
# Synthetic, SQL-shaped role contexts (mirror what context.py produces)
# ---------------------------------------------------------------------------

def _student_ctx(purged: bool = False, route: str = "/student/submissions/sub_s1") -> dict:
    return {
        "role": "STUDENT",
        "portal_routes": {"dashboard": "/student/portal"},
        "student_profile": {"batch_name": "Batch A", "branch_name": "Branch A", "full_name": "Aarav"},
        "analytics": {
            "student_id": "stu_1",
            "exams_count": 4,
            "average_pct": 68.5,
            "consistency_score": 80.0,
            "attempt_rate_pct": 91.0,
            "accuracy_pct": 63.4,
            "trajectory": [
                {"exam_id": f"exam_{i}", "exam_title": f"Physics Test {i + 1}", "percentage": 58.0 + i * 4}
                for i in range(4)
            ],
            "lost_marks_autopsy": [
                {"bucket": "Unattempted", "marks": 12.0},
                {"bucket": "Concept Gaps", "marks": 8.0},
                {"bucket": "Execution Slips", "marks": 5.0},
                {"bucket": "Presentation", "marks": 2.0},
            ],
            "top_recovery_opportunities": [{"criterion": "State Newton's second law", "lost_marks": 8.0}],
        },
        "recent_published_submissions": [
            {
                "submission_id": "sub_s1",
                "exam_title": "Physics Test 1",
                "subject": "Physics",
                "percentage": 58.0,
                "awarded_marks": 58.0,
                "max_marks": 100.0,
                "graded_at": "2026-12-01T00:00:00+00:00",
                "is_document_purged": purged,
                "pdf_days_remaining": 9 if not purged else None,
                "revaluation_window_open": False,
                "route": route,
                "batch_rank": 3,
                "batch_total_ranked": 24,
                "questions": [
                    {"question_id": "Q1", "awarded_marks": 6.0, "max_marks": 10.0, "is_missing": 0},
                    {"question_id": "Q2", "awarded_marks": 0.0, "max_marks": 8.0, "is_missing": 1},
                ],
            }
        ],
        "revaluation_requests": [],
        "missed_or_upcoming_exams": [],
        "live_windows": [],
        "pending_submissions": [],
    }


def _parent_ctx(trajectory=None) -> dict:
    if trajectory is None:
        trajectory = [
            {
                "exam_title": "Physics Test 1",
                "percentage": 58.0,
                "batch_average_pct": 70.0,
                "batch_median_pct": 64.0,
                "batch_sample_n": 12,
            },
            {
                "exam_title": "Physics Test 2",
                "percentage": 66.0,
                "batch_average_pct": 68.0,
                "batch_median_pct": 68.0,
                "batch_sample_n": 12,
            },
        ]
    return {
        "role": "PARENT",
        "student_profile": {"batch_name": "Batch A", "branch_name": "Branch A", "full_name": "Aarav Sharma"},
        "analytics": {
            "student_id": "stu_1",
            "pulse": "IMPROVING",
            "average_pct": 62.0,
            "trajectory": trajectory,
            "root_cause_bars": [
                {"bucket": "Unattempted", "marks": 12.0},
                {"bucket": "Concept Gaps", "marks": 8.0},
                {"bucket": "Execution Slips", "marks": 5.0},
                {"bucket": "Presentation", "marks": 2.0},
            ],
        },
        "recent_published_submissions": [
            {
                "submission_id": "sub_p1",
                "exam_title": "Physics Test 1",
                "subject": "Physics",
                "percentage": 58.0,
                "graded_at": "2026-12-01T00:00:00+00:00",
                "is_document_purged": False,
                "pdf_days_remaining": 9,
                "route": "/parent/submissions/sub_p1",
                "questions": [],
            }
        ],
        "missed_or_upcoming_exams": [{"exam_id": "exam_x", "title": "Chem Test", "subject": "Chemistry", "status": "OPEN"}],
    }


def _branch_ctx(n: int = 12, discrimination=None) -> dict:
    qstats = [
        {
            "question_id": f"Q{i + 1}",
            "max_marks": 10.0,
            "difficulty_p": 0.35 + i * 0.05,
            "discrimination_d": discrimination if i == 0 else None,
            "skip_rate_pct": 10.0 + i,
            "ambiguous_flag": False,
        }
        for i in range(4)
    ]
    return {
        "role": "BRANCH_MANAGER",
        "analytics": {
            "branch_id": "br_test_bvi",
            "published_exams_count": 3,
            "latest_exam": {
                "exam_id": "exam_1",
                "title": "Physics Midterm",
                "mean_pct": 61.0,
                "pass_pct": 72.0,
                "submitted_count": n,
            },
            "score_bands": [
                {"band": "<40%", "count": 3},
                {"band": "40-60%", "count": 8},
                {"band": "60-80%", "count": 12},
                {"band": "80%+", "count": 5},
            ],
            "at_risk_students": [
                {"student_id": "stu_9", "full_name": "Riya", "roll_number": "R09", "average_pct": 32.0}
            ],
            "parent_adoption_pct": 55.0,
            "total_students": 28,
        },
        "item_analysis": {
            "exam_id": "exam_1",
            "exam_title": "Physics Midterm",
            "submitted_count": n,
            "mean_pct": 61.0,
            "median_pct": 63.0,
            "question_stats": qstats,
            "criterion_stats": [
                {"criterion_id": "c1", "criterion_name": "Units", "failure_rate_pct": 62.0, "attempts": n}
            ],
            "integrity_stats": {},
        },
        "artifact_pii": {
            "matched_students": [
                {
                    "student_id": "stu_9",
                    "name": "Riya Sharma",
                    "roll_number": "R09",
                    "student_profile": {"batch_name": "Batch A", "branch_name": "Branch BVI"},
                    "recent_published_submissions": [
                        {"exam_title": "Physics Midterm", "percentage": 32.0, "awarded_marks": 32.0, "max_marks": 100.0}
                    ],
                }
            ]
        },
        "matched_students": [],
    }


def _director_ctx() -> dict:
    return {
        "role": "INSTITUTE_DIRECTOR",
        "analytics": {
            "institute_id": "inst_test_institute",
            "branches": [
                {"branch_id": "br_test_bvi", "branch_name": "BVI", "exams_count": 3, "mean_pct": 61.0, "pass_pct": 72.0, "value_add_pct": 2.1},
                {"branch_id": "br_test_bvii", "branch_name": "BVII", "exams_count": 2, "mean_pct": 55.0, "pass_pct": 64.0, "value_add_pct": -1.4},
            ],
        },
    }


_CTX = {
    "STUDENT": _student_ctx(),
    "PARENT": _parent_ctx(),
    "BRANCH_MANAGER": _branch_ctx(),
    "INSTITUTE_DIRECTOR": _director_ctx(),
}

_QUERIES = {
    "STUDENT": [
        "Show my performance trend",
        "Breakdown of my lost marks",
        "Question by question table",
        "What is my summary?",
        "Make me a next test action plan",
        "Open my checked PDF link",
    ],
    "PARENT": [
        "How is my child progressing over time?",
        "Where are marks lost breakdown",
        "Show recent exams table",
        "Parent summary pulse",
        "Give me a parent brief",
        "Open checked paper link",
    ],
    "BRANCH_MANAGER": [
        "Score band breakdown",
        "Item analysis table for difficulty",
        "Branch summary",
        "Give me a batch debrief brief",
        "Open branch links",
    ],
    "INSTITUTE_DIRECTOR": [
        "Compare branches",
        "KPI matrix table",
        "Institute summary",
        "Weekly executive brief",
        "Open branch links",
    ],
}

_EXPECTED = {
    "STUDENT": set(ARTIFACT_TYPES),
    "PARENT": set(ARTIFACT_TYPES),
    "BRANCH_MANAGER": {"comparison_bar_chart", "structured_data_table", "kpi_summary_strip", "printable_brief_card", "action_link_card"},
    "INSTITUTE_DIRECTOR": {"comparison_bar_chart", "structured_data_table", "kpi_summary_strip", "printable_brief_card", "action_link_card"},
}


def _types_for(role: str, ctx: dict, queries) -> set:
    found = set()
    for query in queries:
        for artifact in build_artifacts(role, query, ctx):
            assert artifact["type"] in ARTIFACT_TYPES
            _DATA_MODEL[artifact["type"]].model_validate(artifact["data"])
            assert artifact["id"].startswith("art_")
            found.add(artifact["type"])
    return found


@pytest.mark.parametrize("role", list(_EXPECTED.keys()))
def test_artifact_types_across_all_roles(role):
    found = _types_for(role, _CTX[role], _QUERIES[role])
    assert _EXPECTED[role] <= found, f"{role} missing {_EXPECTED[role] - found}"


def test_registry_covers_all_six_types_and_caps_at_three():
    union = set()
    for role, ctx in _CTX.items():
        union |= _types_for(role, ctx, _QUERIES[role])
    assert union == set(ARTIFACT_TYPES)

    for role, ctx in _CTX.items():
        cards = build_artifacts(
            role,
            "Give me a complete performance summary, trend, comparison, table, action plan and links",
            ctx,
        )
        assert len(cards) <= 3
        assert len({c["type"] for c in cards}) == len(cards)


def test_non_academic_query_returns_no_cards():
    assert build_artifacts("STUDENT", "hello there", _CTX["STUDENT"]) == []
    assert build_artifacts("STUDENT", "what is the fee refund policy", {"role": "STUDENT", "error": "x"}) == []


# ---------------------------------------------------------------------------
# Token hygiene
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


def test_prior_turns_never_include_artifacts_json(sqlite_factory):
    Session = sqlite_factory
    with Session() as db:
        db.add(
            ChatSession(
                id="chs_t",
                user_id="usr_t",
                role="STUDENT",
                title="t",
                created_at="2026-12-07T00:00:00+00:00",
                updated_at="2026-12-07T00:00:00+00:00",
            )
        )
        db.add(
            ChatMessage(
                id="m1",
                session_id="chs_t",
                user_id="usr_t",
                sender="ASSISTANT",
                content="Your average is 68.5%.",
                artifacts_json='[{"id":"art_secret","marker":"SECRET_CARD_PAYLOAD"}]',
                created_at="2026-12-07T00:00:01+00:00",
            )
        )
        db.add(
            ChatMessage(
                id="m2",
                session_id="chs_t",
                user_id="usr_t",
                sender="USER",
                content="And my rank?",
                created_at="2026-12-07T00:00:02+00:00",
            )
        )
        db.commit()
        turns = _load_prior_turns(db, "chs_t")

    dumped = json.dumps(turns)
    assert "SECRET_CARD_PAYLOAD" not in dumped
    assert "art_secret" not in dumped
    assert [t["text"] for t in turns] == ["Your average is 68.5%.", "And my rank?"]


def test_prompt_hint_is_appended_at_the_end_only_when_cards_attach():
    ctx = _CTX["STUDENT"]
    cards = build_artifacts("STUDENT", "Show my performance summary", ctx)
    assert cards

    plain = _build_prompt_payload("STUDENT", ctx, [], "How did I do?")
    assert plain.rstrip().endswith("USER_QUESTION: How did I do?")
    assert "Attached verified UI cards" not in plain

    hinted = _build_prompt_payload("STUDENT", ctx, [], "How did I do?", cards)
    assert "Attached verified UI cards" in hinted
    assert hinted.index("USER_QUESTION") < hinted.index("Attached verified UI cards")
    assert hinted.rstrip().endswith("referencing the cards.")
    assert "artifacts_json" not in hinted
    assert narrative_hint(cards).startswith("Attached verified UI cards:")


def test_artifact_pii_never_serialized_into_prompt_payload():
    ctx = dict(_CTX["STUDENT"])
    ctx["artifact_pii"] = {
        "matched_students": [
            {
                "student_id": "stu_pii",
                "name": "Zoya Qureshi",
                "roll_number": "PIIROLL-9911",
                "student_profile": {"batch_name": "Batch PII"},
                "recent_published_submissions": [],
            }
        ]
    }
    cards = build_artifacts("STUDENT", "Show my performance summary", ctx)
    for role in ("STUDENT", "PARENT", "BRANCH_MANAGER", "INSTITUTE_DIRECTOR"):
        prompt = _build_prompt_payload(role, ctx, [], "How did I do?", cards)
        assert "Zoya Qureshi" not in prompt
        assert "PIIROLL-9911" not in prompt
        assert "artifact_pii" not in prompt


# ---------------------------------------------------------------------------
# Statistical floors
# ---------------------------------------------------------------------------

def _trend_card(ctx):
    cards = build_artifacts("PARENT", "How is my child progressing over time?", ctx)
    trend = next((c for c in cards if c["type"] == "trend_line_chart"), None)
    assert trend is not None
    return trend


def test_parent_lost_marks_phrasing_surfaces_comparison_card():
    # Regression: "where marks are lost" did not match _COMPARE_RE, so the bar card
    # lost its preference slot to trend/KPI/table and never rendered.
    cards = build_artifacts(
        "PARENT",
        "How is my child doing? Show the progress trend and where marks are lost.",
        _parent_ctx(),
    )
    types = [c["type"] for c in cards]
    assert "comparison_bar_chart" in types, types
    bar = next(c for c in cards if c["type"] == "comparison_bar_chart")
    assert {b["label"] for b in bar["data"]["bars"]} == {
        "Left Blank",
        "Needs Concept Revision",
        "Silly / Calculation Mistakes",
    }


def test_parent_benchmark_suppressed_below_ten_submissions():
    trajectory = [
        {"exam_title": "Test 1", "percentage": 58.0, "batch_average_pct": None, "batch_median_pct": None, "batch_sample_n": 8},
        {"exam_title": "Test 2", "percentage": 66.0, "batch_average_pct": None, "batch_median_pct": None, "batch_sample_n": 8},
    ]
    trend = _trend_card(_parent_ctx(trajectory))
    labels = [s["label"] for s in trend["data"]["series"]]
    assert labels == ["Your child"]
    assert trend["meta"].get("caveat") in (None, "")


def test_parent_benchmark_and_median_included_at_ten_with_skew():
    trajectory = [
        {"exam_title": "Test 1", "percentage": 58.0, "batch_average_pct": 70.0, "batch_median_pct": 64.0, "batch_sample_n": 12},
        {"exam_title": "Test 2", "percentage": 66.0, "batch_average_pct": 68.0, "batch_median_pct": 67.5, "batch_sample_n": 12},
    ]
    trend = _trend_card(_parent_ctx(trajectory))
    labels = [s["label"] for s in trend["data"]["series"]]
    assert labels == ["Your child", "Batch Avg"]
    benchmark = trend["data"]["series"][1]
    assert benchmark["points"][0]["meta"]["median_pct"] == 64.0
    assert "median" in (trend["meta"].get("caveat") or "")


def test_staff_discrimination_omitted_below_fifteen():
    low = build_artifacts("BRANCH_MANAGER", "Item analysis table", _branch_ctx(n=12))
    table = next(c for c in low if c["type"] == "structured_data_table")
    keys = [col["key"] for col in table["data"]["columns"]]
    assert "discrimination" not in keys
    assert "hidden" in (table["meta"].get("caveat") or "").lower()

    ok = build_artifacts("BRANCH_MANAGER", "Item analysis table", _branch_ctx(n=17, discrimination=0.22))
    table_ok = next(c for c in ok if c["type"] == "structured_data_table")
    keys_ok = [col["key"] for col in table_ok["data"]["columns"]]
    assert "discrimination" in keys_ok
    assert "low-confidence" in (table_ok["meta"].get("caveat") or "").lower()


def test_branch_batch_comparison_card_compares_batches_not_one_exam():
    # Regression: "CET-1 vs CET-2" fell through to the single-exam score bands, so
    # the card showed one exam while the prose compared two batches.
    ctx = _branch_ctx()
    ctx["analytics"]["batches"] = [
        {"batch_name": "CET - 1", "students": 29, "students_with_results": 28, "mean_pct": 34.7, "pass_pct": 32.1},
        {"batch_name": "CET - 2", "students": 31, "students_with_results": 30, "mean_pct": 80.4, "pass_pct": 100.0},
    ]
    cards = build_artifacts("BRANCH_MANAGER", "Compare CET-1 and CET-2 batch results side by side", ctx)
    bar = next(c for c in cards if c["type"] == "comparison_bar_chart")
    assert bar["title"] == "Batch comparison"
    assert [(b["label"], b["value"]) for b in bar["data"]["bars"]] == [("CET - 1", 34.7), ("CET - 2", 80.4)]

    # A single batch cannot be compared; the score-band card stays the fallback.
    ctx["analytics"]["batches"] = ctx["analytics"]["batches"][:1]
    single = build_artifacts("BRANCH_MANAGER", "Compare CET-1 and CET-2 batch results side by side", ctx)
    assert next(c for c in single if c["type"] == "comparison_bar_chart")["title"] == "Score-band distribution"


def test_subject_filter_never_relabels_the_latest_exam_snapshot():
    # Live bug: asking for the Maths distribution rendered the latest Physics exam's
    # bands under a "Maths" answer. An unverifiable filter must withhold the card.
    ctx = _branch_ctx()
    ctx["recent_published_submissions"] = [
        {"submission_id": "sub_1", "exam_title": "Physics Midterm", "subject": "Physics", "percentage": 61.0}
    ]
    wrong = build_artifacts(
        "BRANCH_MANAGER",
        "Maths ke exam ka score distribution dikhao",
        ctx,
        requested_types=["comparison_bar_chart"],
        subject="Maths",
    )
    assert wrong == []

    right = build_artifacts(
        "BRANCH_MANAGER",
        "Physics Midterm ka score distribution dikhao",
        ctx,
        requested_types=["comparison_bar_chart"],
        subject="Physics",
    )
    assert [c["type"] for c in right] == ["comparison_bar_chart"]


def test_howto_support_question_never_gets_a_brief_or_kpi_card():
    # Live bug: "Google Drive kaise connect karein?" was answered with a Batch debrief
    # card plus off-topic batch numbers; the answer should be the steps themselves.
    cards = build_artifacts(
        "BRANCH_MANAGER",
        "Students apne student portal se apna Google Drive kaise connect karein?",
        _branch_ctx(),
        requested_types=["printable_brief_card", "kpi_summary_strip"],
    )
    assert cards == []

    # A data card on the same how-to turn is still allowed.
    mixed = build_artifacts(
        "BRANCH_MANAGER",
        "Item analysis table dikhao, aur bachche kaise improve karein?",
        _branch_ctx(),
        requested_types=["structured_data_table"],
    )
    assert [c["type"] for c in mixed] == ["structured_data_table"]


def test_purged_document_suppresses_checked_pdf_link():
    cards = build_artifacts("STUDENT", "Open my checked paper link", _student_ctx(purged=True))
    for card in cards:
        if card["type"] != "action_link_card":
            continue
        labels = [a["label"] for a in card["data"]["actions"]]
        assert "View checked paper" not in labels


def test_parent_never_gets_write_actions_and_bad_routes_are_rejected():
    for query in _QUERIES["PARENT"] + ["File a revaluation for me", "Upload a new paper"]:
        cards = build_artifacts("PARENT", query, _parent_ctx())
        for card in cards:
            if card["type"] != "action_link_card":
                continue
            for action in card["data"]["actions"]:
                assert action["href"].startswith("/parent/")
                assert is_allowed_route(action["href"])
                label = action["label"].lower()
                for forbidden in ("revaluation", "upload", "drive", "sync", "file"):
                    assert forbidden not in label

    assert is_allowed_route("https://evil.example/student/x") is False
    assert is_allowed_route("javascript:alert(1)") is False
    assert is_allowed_route("//evil.example/student") is False
    assert is_allowed_route("/admin/tenancy") is False
    assert is_allowed_route("/student/portal") is True

    with pytest.raises(ValidationError):
        ActionItem(label="bad", href="javascript:alert(1)")

    # A hostile href from the DB/context is dropped rather than rendered.
    hostile = _student_ctx(purged=False, route="javascript:alert(1)")
    for card in build_artifacts("STUDENT", "Open my checked paper link", hostile):
        for action in card.get("data", {}).get("actions", []):
            assert is_allowed_route(action["href"])


# ---------------------------------------------------------------------------
# Persistence, reload and DEGRADED fallback
# ---------------------------------------------------------------------------

@contextmanager
def _local_session(Session):
    db = Session()
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def _auth_headers(uid, role, **extra):
    _user_auth_cache.set(uid, (True, 0))
    token = create_access_token({"sub": uid, "role": role, **extra})
    return {"Authorization": f"Bearer {token}"}


def _install_degraded(monkeypatch, Session, role="STUDENT"):
    @contextmanager
    def _session():
        with _local_session(Session) as db:
            yield db

    ctx = _CTX[role]
    monkeypatch.setattr(orchestrator, "get_chat_session", _session)
    monkeypatch.setattr(
        orchestrator,
        "build_role_context",
        lambda db, cu, student_id=None, branch_id=None, query="", prior_turns=None, **kwargs: ctx,
    )
    monkeypatch.setattr(orchestrator, "embed_query", lambda query: None)

    class _Boom:
        def __init__(self, *args, **kwargs):
            raise RuntimeError("LLM unavailable")

    monkeypatch.setattr(orchestrator.genai, "Client", _Boom)
    return _session


def test_artifacts_persist_reload_and_survive_degraded_llm(monkeypatch, sqlite_factory):
    Session = sqlite_factory
    _install_degraded(monkeypatch, Session)

    user = {"sub": "usr_art_test", "role": "STUDENT", "institute_id": "inst_test_institute"}
    result = ChatOrchestrator.ask(current_user=user, query="Show my performance summary")
    artifacts = result["artifacts"]
    assert artifacts, "verified SQL cards must exist even when the LLM fails"
    assert result["reply"]

    with Session() as db:
        rows = db.scalars(select(ChatMessage).where(ChatMessage.session_id == result["session_id"])).all()
    assistant = next(m for m in rows if m.sender == "ASSISTANT")
    assert assistant.artifacts_json
    stored = json.loads(assistant.artifacts_json)
    assert [c["id"] for c in stored] == [c["id"] for c in artifacts]

    # Prior-turn loading for the next LLM call stays text-only.
    with Session() as db:
        turns = _load_prior_turns(db, result["session_id"])
    assert "art_" not in json.dumps(turns)

    # SSE: artifact event lands before any token.
    events = list(
        ChatOrchestrator.ask_stream(current_user=user, query="Show my performance summary")
    )
    artifact_events = [e for e in events if "event: artifact" in e]
    assert artifact_events, events[:3]
    payload = json.loads(artifact_events[0].split("data: ", 1)[1].strip())
    assert payload["type"] == "artifact" and payload["artifacts"]

    # History endpoint rehydrates the same cards.
    @contextmanager
    def _session():
        with _local_session(Session) as db:
            yield db

    monkeypatch.setattr(chat_router, "get_chat_session", _session)
    client = TestClient(app)
    res = client.get(
        f"/api/chat/sessions/{result['session_id']}/messages",
        headers=_auth_headers("usr_art_test", "STUDENT"),
    )
    assert res.status_code == 200, res.text
    messages = res.json()["messages"]
    assistant_msgs = [m for m in messages if m["sender"] == "ASSISTANT"]
    assert any(m["artifacts"] for m in assistant_msgs)
    first = next(m for m in assistant_msgs if m["artifacts"])
    assert first["artifacts"][0]["type"] in ARTIFACT_TYPES


class _ToolCallOnlyPart:
    """A streamed chunk carrying a function call and no prose, as Gemini emits it."""

    text = None
    function_calls = [
        SimpleNamespace(name="request_artifact", args={"artifact_type": "structured_data_table"})
    ]
    usage_metadata = None


_FOLLOWUP_PROSE = (
    "You lost 8 marks on unattempted steps in the POSL test, which is more than any "
    "single science topic cost you."
)


class _FollowupProsePart:
    text = _FOLLOWUP_PROSE
    function_calls = None
    usage_metadata = None


class _ToolCallOnlyClient:
    """First turn: a bare function call. Follow-up turn: prose, as the real model does."""

    last = None

    def __init__(self, *args, **kwargs):
        self.models = self
        self.requests = []
        self._content_turns = 0
        self._stream_turns = 0
        _ToolCallOnlyClient.last = self

    def generate_content(self, **kwargs):
        self.requests.append(kwargs)
        self._content_turns += 1
        return _ToolCallOnlyPart() if self._content_turns == 1 else _FollowupProsePart()

    def generate_content_stream(self, **kwargs):
        self.requests.append(kwargs)
        self._stream_turns += 1
        part = _ToolCallOnlyPart() if self._stream_turns == 1 else _FollowupProsePart()
        return iter([part])


def test_ask_endpoint_uses_tool_calls_like_stream(monkeypatch, sqlite_factory):
    Session = sqlite_factory

    @contextmanager
    def _session():
        with _local_session(Session) as db:
            yield db

    monkeypatch.setattr(orchestrator, "get_chat_session", _session)
    monkeypatch.setattr(
        orchestrator,
        "build_role_context",
        lambda db, cu, student_id=None, branch_id=None, query="", prior_turns=None, **kwargs: _CTX["STUDENT"],
    )
    monkeypatch.setattr(orchestrator, "embed_query", lambda query: None)
    monkeypatch.setattr(orchestrator, "get_ordered_chat_keys", lambda: ["fake-key"])
    monkeypatch.setattr(orchestrator.genai, "Client", _ToolCallOnlyClient)

    user = {"sub": "usr_ask_tool", "role": "STUDENT", "institute_id": "inst_test_institute"}
    # A greeting has no academic intent, so only the tool call can produce a card.
    result = ChatOrchestrator.ask(current_user=user, query="hello there")

    assert [a["type"] for a in result["artifacts"]] == ["structured_data_table"]
    assert result["reply"] == _FOLLOWUP_PROSE
    assert "breakdown from your records" not in result["reply"].lower()

    # The second pass must disable function calling and keep the full role persona
    # so the answer can be written from the context already in the turn.
    followup = _ToolCallOnlyClient.last.requests[1]
    assert followup["config"].tools is None
    assert followup["config"].tool_config.function_calling_config.mode == "NONE"
    assert followup["config"].system_instruction == orchestrator._system_prompt("STUDENT")
    # The follow-up continues on the full turn (prompt + tool call + response), not
    # a stripped single-message turn, so cards and question context survive.
    assert len(followup["contents"]) >= 3
    assert followup["contents"][-2].role == "model"
    last_turn = followup["contents"][-1]
    assert last_turn.role == "user"
    function_response = last_turn.parts[0].function_response
    assert function_response is not None
    payload = function_response.response
    assert payload["status"] == "attached"
    assert "already provided above" in payload["instruction"]


def test_followup_turn_carries_only_card_figures():
    card = {
        "type": "structured_data_table",
        "title": "Question breakdown",
        "data": {
            "columns": [{"key": "q", "label": "Question"}, {"key": "marks", "label": "Marks"}],
            "rows": [{"q": "Q1", "marks": 3.5}, {"q": "Q2", "marks": 0}],
        },
    }
    contents = orchestrator._followup_contents("Question by question", [card], False)
    assert len(contents) == 1 and contents[0].role == "user"
    text = "".join(p.text or "" for p in contents[0].parts)
    assert "Question breakdown" in text
    assert "Q1" in text and "3.5" in text
    assert len(text) < 500

    nav = orchestrator._followup_contents(
        "where do I see my checked paper",
        [],
        True,
        [("View checked paper", "/student/exams")],
    )
    nav_text = "".join(p.text or "" for p in nav[0].parts)
    assert "/student/exams" in nav_text
    assert "No card is attached" in nav_text


def test_navigation_intent_detection():
    assert orchestrator._is_navigation_query("where do I see his checked paper")
    assert orchestrator._is_navigation_query("how do I download the pdf")
    assert orchestrator._is_navigation_query("where is my revaluation page")
    assert orchestrator._is_navigation_query("which page has the exam history")
    # Study and analysis questions must not be treated as navigation.
    assert not orchestrator._is_navigation_query("how do I get better at physics")
    assert not orchestrator._is_navigation_query("where did he lose marks in 3.8 flash")
    assert not orchestrator._is_navigation_query("how many chapters are there in 12th physics")


def test_navigation_question_gets_prose_not_a_brief_card(monkeypatch, sqlite_factory):
    Session = sqlite_factory

    @contextmanager
    def _session():
        with _local_session(Session) as db:
            yield db

    monkeypatch.setattr(orchestrator, "get_chat_session", _session)
    monkeypatch.setattr(
        orchestrator,
        "build_role_context",
        lambda db, cu, student_id=None, branch_id=None, query="", prior_turns=None, **kwargs: _CTX["STUDENT"],
    )
    monkeypatch.setattr(orchestrator, "embed_query", lambda query: None)
    monkeypatch.setattr(orchestrator, "get_ordered_chat_keys", lambda: ["fake-key"])
    monkeypatch.setattr(orchestrator.genai, "Client", _ToolCallOnlyClient)

    user = {"sub": "usr_nav", "role": "STUDENT", "institute_id": "inst_test_institute"}
    # Gemini wrongly asks for a printable brief; the server must drop the card and
    # still answer the navigation question in prose.
    result = ChatOrchestrator.ask(
        current_user=user, query="where do I see my checked paper"
    )
    assert result["artifacts"] == []
    assert result["reply"] == _FOLLOWUP_PROSE

    events = list(
        ChatOrchestrator.ask_stream(
            current_user=user, query="where do I see my checked paper"
        )
    )
    assert not any("event: artifact" in event for event in events)
    payloads = [
        json.loads(line[6:])
        for event in events
        for line in event.splitlines()
        if line.startswith("data: ")
    ]
    text = "".join(p.get("text") or "" for p in payloads if p.get("type") == "chunk")
    assert _FOLLOWUP_PROSE in text


class _TextOnlyPart:
    text = "Here is a short explanation of the topic."
    function_calls = None
    usage_metadata = None


class _TextOnlyClient:
    def __init__(self, *args, **kwargs):
        self.models = self

    def generate_content(self, **kwargs):
        return _TextOnlyPart()

    def generate_content_stream(self, **kwargs):
        return iter([_TextOnlyPart()])


def test_healthy_turn_without_tool_call_adds_no_cards(monkeypatch, sqlite_factory):
    Session = sqlite_factory

    @contextmanager
    def _session():
        with _local_session(Session) as db:
            yield db

    monkeypatch.setattr(orchestrator, "get_chat_session", _session)
    monkeypatch.setattr(
        orchestrator,
        "build_role_context",
        lambda db, cu, student_id=None, branch_id=None, query="", prior_turns=None, **kwargs: _CTX["STUDENT"],
    )
    monkeypatch.setattr(orchestrator, "embed_query", lambda query: None)
    monkeypatch.setattr(orchestrator, "get_ordered_chat_keys", lambda: ["fake-key"])
    monkeypatch.setattr(orchestrator.genai, "Client", _TextOnlyClient)

    user = {"sub": "usr_text_only", "role": "STUDENT", "institute_id": "inst_test_institute"}
    # The query has deterministic intent, but Gemini answered in prose without asking
    # for a card, so both endpoints must stay card-free.
    result = ChatOrchestrator.ask(current_user=user, query="Show my performance trend")
    assert result["artifacts"] == []

    events = list(
        ChatOrchestrator.ask_stream(current_user=user, query="Show my performance trend")
    )
    assert not any("event: artifact" in event for event in events)


def test_tool_call_only_turn_speaks_instead_of_apologising(monkeypatch, sqlite_factory):
    Session = sqlite_factory

    @contextmanager
    def _session():
        with _local_session(Session) as db:
            yield db

    monkeypatch.setattr(orchestrator, "get_chat_session", _session)
    monkeypatch.setattr(
        orchestrator,
        "build_role_context",
        lambda db, cu, student_id=None, branch_id=None, query="", prior_turns=None, **kwargs: _CTX["STUDENT"],
    )
    monkeypatch.setattr(orchestrator, "embed_query", lambda query: None)
    monkeypatch.setattr(orchestrator, "get_ordered_chat_keys", lambda: ["fake-key"])
    monkeypatch.setattr(orchestrator.genai, "Client", _ToolCallOnlyClient)

    user = {"sub": "usr_tool_only", "role": "STUDENT", "institute_id": "inst_test_institute"}
    events = list(ChatOrchestrator.ask_stream(current_user=user, query="Question by question table"))

    payloads = []
    for event in events:
        for line in event.splitlines():
            if line.startswith("data: "):
                payloads.append(json.loads(line[6:]))

    text = "".join(p.get("text") or "" for p in payloads if p.get("type") == "chunk")
    assert text.strip(), events
    assert "experiencing issues" not in text.lower()

    cards = [p for p in payloads if p.get("type") == "artifact"]
    assert cards and cards[0]["artifacts"][0]["type"] == "structured_data_table"

    # A genuine outage (no tool call, no text) must still surface the error message
    # rather than the tool-call lead-in.
    class _BoomClient:
        def __init__(self, *args, **kwargs):
            raise RuntimeError("LLM unavailable")

    monkeypatch.setattr(orchestrator.genai, "Client", _BoomClient)
    outage_events = list(
        ChatOrchestrator.ask_stream(current_user=user, query="Question by question table")
    )
    outage_text = "".join(
        p.get("text") or ""
        for event in outage_events
        for line in event.splitlines()
        if line.startswith("data: ")
        for p in [json.loads(line[6:])]
        if p.get("type") == "chunk"
    )
    assert "experiencing issues" in outage_text.lower()


def test_artifacts_json_column_matches_migration_head():
    from backend.app.db.models import ChatMessage as Model

    assert "artifacts_json" in Model.__table__.columns
    assert Model.__table__.columns["artifacts_json"].nullable is True
