"""Unit tests for Mark AI dynamic Suggested Query Chips."""

from datetime import datetime, timezone
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.app.db.base import Base
from backend.app.db.models import (
    Batch,
    Branch,
    ChatMessage,
    ChatSession,
    Exam,
    Institute,
    ParentStudent,
    RevaluationRequest,
    Student,
    Submission,
    User,
)
from backend.app.chat.suggestions import (
    _build_staff_pool,
    _build_student_or_parent_pool,
    get_suggested_chips,
    invalidate_suggestions_cache,
)


@pytest.fixture()
def db_session():
    invalidate_suggestions_cache()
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


def _seed_env(db):
    now = datetime.now(timezone.utc).isoformat()
    db.add(Institute(id="inst_t", name="Test Inst", code="TI"))
    db.add(Branch(id="br_t", institute_id="inst_t", name="Borivali", code="BV", city="Mumbai", last_roll_sequence=0))
    db.add(Batch(id="ba_11", branch_id="br_t", name="11th CET", academic_year="2026"))

    db.add(User(id="usr_stu", institute_id="inst_t", role="STUDENT", full_name="Aarav Mehta", is_active=1, token_version=1))
    db.add(User(id="usr_peer", institute_id="inst_t", role="STUDENT", full_name="Secret Peer", is_active=1, token_version=1))
    db.add(User(id="usr_par", institute_id="inst_t", role="PARENT", full_name="Parent Mehta", is_active=1, token_version=1))
    db.add(User(id="usr_bm", institute_id="inst_t", branch_id="br_t", role="BRANCH_MANAGER", full_name="Manager", is_active=1, token_version=1))
    db.add(User(id="usr_dir", institute_id="inst_t", role="INSTITUTE_DIRECTOR", full_name="Director", is_active=1, token_version=1))
    db.add(User(id="usr_root", institute_id=None, role="ROOT_ADMIN", full_name="Root", is_active=1, token_version=1))

    db.add(Student(id="stu_1", batch_id="ba_11", user_id="usr_stu", student_id_num="001", roll_number="TI-BV-001", full_name="Aarav Mehta", account_claimed=1))
    db.add(Student(id="stu_2", batch_id="ba_11", user_id="usr_peer", student_id_num="002", roll_number="TI-BV-002", full_name="Secret Peer", account_claimed=1))
    db.add(ParentStudent(id="ps_1", parent_user_id="usr_par", student_id="stu_1", institute_id="inst_t", is_active=1, created_at=now))

    # Recent published exam (within 7 days) + unpublished draft exam
    db.add(Exam(id="ex_pub", institute_id="inst_t", branch_id="br_t", title="11th Chemistry Structure of Atom", subject="Chemistry", total_marks=25.0, is_published=1, published_at=now, status="PUBLISHED", lifecycle_status="PUBLISHED", created_at=now, updated_at=now))
    db.add(Exam(id="ex_draft", institute_id="inst_t", branch_id="br_t", title="Secret Unpublished Draft", subject="Physics", total_marks=25.0, is_published=0, status="DRAFT", lifecycle_status="DRAFT", created_at=now, updated_at=now))

    db.add(Submission(id="sub_1", exam_id="ex_pub", batch_id="ba_11", student_id="stu_1", student_name="Aarav Mehta", roll_number="TI-BV-001", original_file_path="submissions/sub_1.pdf", canonical_pdf_path="submissions/sub_1.pdf", publication_status="PUBLISHED", status="COMPLETED", total_awarded_marks=20.0, max_marks=25.0, created_at=now, updated_at=now))
    db.add(Submission(id="sub_draft", exam_id="ex_draft", batch_id="ba_11", student_id="stu_1", student_name="Aarav Mehta", roll_number="TI-BV-001", original_file_path="submissions/sub_draft.pdf", canonical_pdf_path="submissions/sub_draft.pdf", publication_status="UNPUBLISHED", status="UPLOADED", max_marks=25.0, created_at=now, updated_at=now))
    db.add(RevaluationRequest(id="rev_1", submission_id="sub_1", student_id="stu_1", exam_id="ex_pub", question_ids_json='["Q1"]', student_reason="Check step", status="SUBMITTED", requested_at=now, expires_at=now))
    db.commit()


def test_student_chips_timeline_and_privacy(db_session):
    _seed_env(db_session)
    res = get_suggested_chips(
        db_session,
        current_user={"sub": "usr_stu", "role": "STUDENT", "institute_id": "inst_t"},
        seed=0,
    )
    chips = res["chips"]
    assert 3 <= len(chips) <= 4
    joined = " ".join(c["prompt"] for c in chips)
    assert "Structure of Atom" in joined
    assert "Secret Unpublished Draft" not in joined
    assert "Secret Peer" not in joined


def test_rotation_changes_selection(db_session):
    _seed_env(db_session)
    user = {"sub": "usr_stu", "role": "STUDENT", "institute_id": "inst_t"}
    first = get_suggested_chips(db_session, current_user=user, seed=0)["chips"]
    first_ids = [c["id"] for c in first]
    second = get_suggested_chips(db_session, current_user=user, exclude_ids=first_ids, seed=1)["chips"]
    assert [c["id"] for c in second] != first_ids


def test_all_other_roles_receive_valid_chips(db_session):
    _seed_env(db_session)
    for uid, role in [
        ("usr_par", "PARENT"),
        ("usr_bm", "BRANCH_MANAGER"),
        ("usr_dir", "INSTITUTE_DIRECTOR"),
        ("usr_root", "ROOT_ADMIN"),
    ]:
        res = get_suggested_chips(
            db_session,
            current_user={"sub": uid, "role": role, "institute_id": "inst_t", "branch_id": "br_t"},
            seed=0,
        )
        assert 3 <= len(res["chips"]) <= 4


def test_chat_topic_trends_no_leakage(db_session):
    _seed_env(db_session)
    now = datetime.now(timezone.utc).isoformat()

    # Create a second branch in inst_t and a second institute (cross-tenant isolation test)
    db_session.add(Branch(id="br_other", institute_id="inst_t", name="Andheri", code="AN", city="Mumbai", last_roll_sequence=0))
    db_session.add(Batch(id="ba_other", branch_id="br_other", name="11th CET", academic_year="2026"))
    db_session.add(User(id="usr_br2", institute_id="inst_t", branch_id="br_other", role="STUDENT", full_name="Other Branch Stu", is_active=1, token_version=1))
    db_session.add(Student(id="stu_br2", batch_id="ba_other", user_id="usr_br2", student_id_num="003", roll_number="TI-AN-003", full_name="Other Branch Stu", account_claimed=1))

    db_session.add(Institute(id="inst_ext", name="External Inst", code="EX"))
    db_session.add(Branch(id="br_ext", institute_id="inst_ext", name="Pune", code="PN", city="Pune", last_roll_sequence=0))
    db_session.add(Batch(id="ba_ext", branch_id="br_ext", name="11th CET", academic_year="2026"))
    db_session.add(User(id="usr_ext1", institute_id="inst_ext", branch_id="br_ext", role="STUDENT", full_name="Ext Stu 1", is_active=1, token_version=1))
    db_session.add(User(id="usr_ext2", institute_id="inst_ext", branch_id="br_ext", role="STUDENT", full_name="Ext Stu 2", is_active=1, token_version=1))
    db_session.add(Student(id="stu_ext1", batch_id="ba_ext", user_id="usr_ext1", student_id_num="004", roll_number="EX-PN-004", full_name="Ext Stu 1", account_claimed=1))
    db_session.add(Student(id="stu_ext2", batch_id="ba_ext", user_id="usr_ext2", student_id_num="005", roll_number="EX-PN-005", full_name="Ext Stu 2", account_claimed=1))

    # 1. Own chat by usr_stu with private PII text + chapter keyword "Gravitation"
    db_session.add(ChatSession(id="cs_stu", user_id="usr_stu", institute_id="inst_t", role="STUDENT", title="Private 9876543210", created_at=now, updated_at=now))
    db_session.add(ChatMessage(id="cm_stu_1", session_id="cs_stu", user_id="usr_stu", sender="USER", content="Explain Gravitation and my phone 9876543210", created_at=now))

    # 2. Two distinct peers in ba_11 ask about "Laws of Motion" (Std XI) -> meets k>=2 batch trend
    db_session.add(ChatSession(id="cs_p1", user_id="usr_stu", institute_id="inst_t", role="STUDENT", title="Help", created_at=now, updated_at=now))
    db_session.add(ChatMessage(id="cm_p1", session_id="cs_p1", user_id="usr_stu", sender="USER", content="Doubt in Laws of Motion", created_at=now))
    db_session.add(ChatSession(id="cs_p2", user_id="usr_peer", institute_id="inst_t", role="STUDENT", title="Secret peer title", created_at=now, updated_at=now))
    db_session.add(ChatMessage(id="cm_p2", session_id="cs_p2", user_id="usr_peer", sender="USER", content="Secret peer message on Laws of Motion", created_at=now))

    # 3. Other branch (br_other) asks about "Electrostatics"
    db_session.add(ChatSession(id="cs_br2", user_id="usr_br2", institute_id="inst_t", role="STUDENT", title="Electrostatics", created_at=now, updated_at=now))
    db_session.add(ChatMessage(id="cm_br2", session_id="cs_br2", user_id="usr_br2", sender="USER", content="Explain Electrostatics", created_at=now))

    # 4. External institute (inst_ext) 2 students ask about "Rotational Dynamics"
    db_session.add(ChatSession(id="cs_ext1", user_id="usr_ext1", institute_id="inst_ext", role="STUDENT", title="Rotational", created_at=now, updated_at=now))
    db_session.add(ChatMessage(id="cm_ext1", session_id="cs_ext1", user_id="usr_ext1", sender="USER", content="Explain Rotational Dynamics", created_at=now))
    db_session.add(ChatSession(id="cs_ext2", user_id="usr_ext2", institute_id="inst_ext", role="STUDENT", title="Rotational", created_at=now, updated_at=now))
    db_session.add(ChatMessage(id="cm_ext2", session_id="cs_ext2", user_id="usr_ext2", sender="USER", content="Doubt in Rotational Dynamics", created_at=now))
    db_session.commit()

    stu_pool = _build_student_or_parent_pool(db_session, user_id="usr_stu", role="STUDENT")
    stu_ids = {c["id"] for c in stu_pool}
    stu_text = " ".join(f"{c['label']} {c['prompt']}" for c in stu_pool)
    assert "chat_self_0" in stu_ids
    assert "chat_trend_0" in stu_ids
    assert "Gravitation" in stu_text
    assert "Laws of Motion" in stu_text
    assert "9876543210" not in stu_text
    assert "Secret peer" not in stu_text
    assert "Rotational Dynamics" not in stu_text
    assert "Electrostatics" not in stu_text

    # usr_peer has NO own Gravitation chip, and Gravitation has only 1 user -> must NOT leak to usr_peer!
    peer_pool = _build_student_or_parent_pool(db_session, user_id="usr_peer", role="STUDENT")
    peer_text = " ".join(f"{c['label']} {c['prompt']}" for c in peer_pool)
    assert "Gravitation" not in peer_text
    assert "Laws of Motion" in peer_text

    # Branch Manager of br_t sees Gravitation/Thermodynamics, NEVER br_other (Electrostatics) or inst_ext (Rotational Dynamics)
    bm_pool = _build_staff_pool(db_session, current_user={"sub": "usr_bm", "role": "BRANCH_MANAGER", "institute_id": "inst_t", "branch_id": "br_t"}, role="BRANCH_MANAGER")
    bm_text = " ".join(f"{c['label']} {c['prompt']}" for c in bm_pool)
    assert "staff_chat_trend_0" in {c["id"] for c in bm_pool}
    assert "Electrostatics" not in bm_text
    assert "Rotational Dynamics" not in bm_text
    assert "9876543210" not in bm_text

    # Institute Director of inst_t sees inst_t trends, NEVER inst_ext (Rotational Dynamics)
    dir_pool = _build_staff_pool(db_session, current_user={"sub": "usr_dir", "role": "INSTITUTE_DIRECTOR", "institute_id": "inst_t"}, role="INSTITUTE_DIRECTOR")
    dir_text = " ".join(f"{c['label']} {c['prompt']}" for c in dir_pool)
    assert "Rotational Dynamics" not in dir_text


def test_multi_rotation_diversity_and_pool_depth(db_session):
    _seed_env(db_session)
    for uid, role in [
        ("usr_stu", "STUDENT"),
        ("usr_par", "PARENT"),
        ("usr_bm", "BRANCH_MANAGER"),
        ("usr_dir", "INSTITUTE_DIRECTOR"),
        ("usr_root", "ROOT_ADMIN"),
    ]:
        user = {"sub": uid, "role": role, "institute_id": "inst_t", "branch_id": "br_t"}
        seen_ids = []
        for seed in range(5):
            res = get_suggested_chips(db_session, current_user=user, exclude_ids=seen_ids, seed=seed)
            assert res["pool_size"] >= 16, f"Expected >=16 pool_size for {role}, got {res['pool_size']}"
            assert len(res["chips"]) == 4
            seen_ids.extend(c["id"] for c in res["chips"])
        # 5 rotations x 4 chips = 20 slots; at least 15 must be unique (pool >= 16)
        assert len(set(seen_ids)) >= 15, f"Too many repeats for {role}: {len(set(seen_ids))}"
