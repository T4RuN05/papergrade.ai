"""Campaign-driven banner resolver & telemetry tests (local SQLite only)."""

from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.app.db.base import Base, get_iso_now
from backend.app.db.models import (
    Batch,
    Branch,
    CampaignRecipient,
    Institute,
    InstituteSettings,
    NotificationCampaign,
    ParentStudent,
    Student,
    User,
)
from backend.app.services import institute_settings_service as iss
from backend.app.services.banner_service import (
    dismiss_banner,
    invalidate_banner_cache,
    list_banners,
    mark_parent_phone_banners_completed,
    record_banner_click,
    record_banner_seen,
    resolve_campaign_banners,
)
from backend.app.services.campaign_service import (
    campaign_funnel,
    list_active_banner_campaigns_summary,
)


@pytest.fixture()
def db_session(monkeypatch):
    invalidate_banner_cache()
    iss.invalidate_institute_settings_cache()
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

    @contextmanager
    def _fake_session():
        with Session() as s:
            yield s

    monkeypatch.setattr(iss, "get_session", _fake_session)
    with Session() as db:
        yield db
    invalidate_banner_cache()
    iss.invalidate_institute_settings_cache()
    Base.metadata.drop_all(engine)
    engine.dispose()


def _seed(db, *, parent_phone=None, institute_config=None):
    now = get_iso_now()
    db.add(Institute(id="inst_x", name="Test Institute", code="TX", created_at=now))
    if institute_config is not None:
        db.add(
            InstituteSettings(
                institute_id="inst_x",
                config_json=institute_config,
                updated_at=now,
            )
        )
    db.add(
        Branch(
            id="br_x",
            institute_id="inst_x",
            name="Borivali",
            code="BX",
            city="Mumbai",
            last_roll_sequence=0,
            created_at=now,
        )
    )
    db.add(
        Branch(
            id="br_y",
            institute_id="inst_x",
            name="Kandivali",
            code="KY",
            city="Mumbai",
            last_roll_sequence=0,
            created_at=now,
        )
    )
    db.add_all(
        [
            Batch(id="batch_x", branch_id="br_x", name="11th CET", academic_year="2026", created_at=now, updated_at=now),
            Batch(id="batch_y", branch_id="br_y", name="12th NEET", academic_year="2026", created_at=now, updated_at=now),
        ]
    )
    db.add_all(
        [
            User(id="usr_x", institute_id="inst_x", role="STUDENT", full_name="Student X", is_active=1, token_version=1, created_at=now),
            User(id="usr_y", institute_id="inst_x", role="STUDENT", full_name="Student Y", is_active=1, token_version=1, created_at=now),
            User(id="usr_par", institute_id="inst_x", role="PARENT", full_name="Parent X", is_active=1, token_version=1, created_at=now),
        ]
    )
    db.add_all(
        [
            Student(id="stu_x", batch_id="batch_x", user_id="usr_x", student_id_num="100", roll_number="BX-100", full_name="Student X", parent_phone=parent_phone, account_claimed=1, created_at=now),
            Student(id="stu_y", batch_id="batch_y", user_id="usr_y", student_id_num="101", roll_number="KY-101", full_name="Student Y", parent_phone=None, account_claimed=1, created_at=now),
        ]
    )
    db.commit()


def _campaign(
    db,
    *,
    cmp_id="cmp_x",
    surface="BANNER",
    status="SENT",
    dismiss_policy="PERMANENT",
    action_type="LINK",
    priority=55,
    banner_ends_at=None,
    title="Parent Portal is live",
):
    now = get_iso_now()
    c = NotificationCampaign(
        id=cmp_id,
        institute_id="inst_x",
        name=f"Campaign {cmp_id}",
        category="ONBOARDING",
        tier="BROADCAST",
        channels_json='["banner"]' if surface == "BANNER" else '["inapp", "push"]',
        surface=surface,
        dismiss_policy=dismiss_policy,
        action_type=action_type,
        banner_priority=priority,
        banner_ends_at=banner_ends_at,
        title=title,
        body="Ask your parent to sign in with your roll number.",
        audience_json='{"roles":["STUDENT"]}',
        status=status,
        created_at=now,
        updated_at=now,
    )
    db.add(c)
    db.commit()
    return c


def _recipient(db, cmp_id, user_id, *, status="BANNER_READY"):
    now = get_iso_now()
    r = CampaignRecipient(
        campaign_id=cmp_id,
        user_id=user_id,
        status=status,
        created_at=now,
        sent_at=now if status in ("BANNER_READY", "INAPP_WRITTEN", "PUSH_SENT") else None,
    )
    db.add(r)
    db.commit()
    return r


def test_only_delivered_statuses_surface_banners_and_respect_priority(db_session):
    _seed(db_session)
    _campaign(db_session, cmp_id="cmp_low", priority=30)
    _campaign(db_session, cmp_id="cmp_high", priority=80)
    _campaign(db_session, cmp_id="cmp_pending", priority=90)
    _campaign(db_session, cmp_id="cmp_skipped", priority=95)

    _recipient(db_session, "cmp_low", "usr_x", status="INAPP_WRITTEN")
    _recipient(db_session, "cmp_high", "usr_x", status="BANNER_READY")
    _recipient(db_session, "cmp_pending", "usr_x", status="PENDING")
    _recipient(db_session, "cmp_skipped", "usr_x", status="SKIPPED")

    banners = list_banners(db_session, "usr_x")
    assert [b["id"] for b in banners] == ["campaign:cmp_high", "campaign:cmp_low"]


def test_edit_parent_phone_suppressed_when_phone_present_linked_or_disabled(db_session):
    _seed(db_session, parent_phone="9876543210")
    future = (datetime.now(timezone.utc) + timedelta(days=7)).isoformat()
    _campaign(
        db_session,
        cmp_id="cmp_phone",
        dismiss_policy="PER_SESSION",
        action_type="EDIT_PARENT_PHONE",
        banner_ends_at=future,
    )
    _recipient(db_session, "cmp_phone", "usr_x", status="BANNER_READY")
    _recipient(db_session, "cmp_phone", "usr_y", status="BANNER_READY")

    # usr_x already has parent_phone -> dynamically suppressed
    assert resolve_campaign_banners(db_session, "usr_x") == []
    # usr_y has no parent_phone -> banner shown with edit_parent_phone CTA
    by = resolve_campaign_banners(db_session, "usr_y")
    assert len(by) == 1
    assert by[0]["action_type"] == "EDIT_PARENT_PHONE"
    assert any(a["kind"] == "edit_parent_phone" for a in by[0]["actions"])

    # Active ParentStudent link suppresses banner even if parent_phone cleared
    db_session.add(
        ParentStudent(
            id="ps_y",
            parent_user_id="usr_par",
            student_id="stu_y",
            institute_id="inst_x",
            is_active=1,
            created_at=get_iso_now(),
        )
    )
    db_session.commit()
    assert resolve_campaign_banners(db_session, "usr_y") == []


def test_seen_and_click_telemetry_are_idempotent(db_session):
    _seed(db_session)
    _campaign(db_session, cmp_id="cmp_tel")
    _recipient(db_session, "cmp_tel", "usr_x", status="BANNER_READY")

    assert record_banner_seen(db_session, "usr_x", "campaign:cmp_tel")["status"] == "recorded"
    rec1 = db_session.scalar(
        select(CampaignRecipient).where(
            CampaignRecipient.campaign_id == "cmp_tel",
            CampaignRecipient.user_id == "usr_x",
        )
    )
    first_seen = rec1.banner_seen_at
    assert first_seen is not None

    record_banner_seen(db_session, "usr_x", "campaign:cmp_tel")
    record_banner_click(db_session, "usr_x", "campaign:cmp_tel")
    first_click = rec1.banner_clicked_at
    record_banner_click(db_session, "usr_x", "campaign:cmp_tel")

    db_session.expire_all()
    rec2 = db_session.scalar(
        select(CampaignRecipient).where(
            CampaignRecipient.campaign_id == "cmp_tel",
            CampaignRecipient.user_id == "usr_x",
        )
    )
    assert rec2.banner_seen_at == first_seen
    assert rec2.banner_clicked_at == first_click


def test_active_banner_summary_filters_and_pagination(db_session):
    _seed(db_session)
    future = (datetime.now(timezone.utc) + timedelta(days=5)).isoformat()
    _campaign(
        db_session,
        cmp_id="cmp_audit",
        dismiss_policy="PER_SESSION",
        action_type="EDIT_PARENT_PHONE",
        banner_ends_at=future,
    )
    _recipient(db_session, "cmp_audit", "usr_x", status="BANNER_READY")
    _recipient(db_session, "cmp_audit", "usr_y", status="BANNER_READY")
    # PENDING recipient must NOT appear in delivered audit counts
    _campaign(db_session, cmp_id="cmp_mid", dismiss_policy="PERMANENT", status="SENDING")
    _recipient(db_session, "cmp_mid", "usr_x", status="PENDING")

    dismiss_banner(db_session, "usr_x", "campaign:cmp_audit")
    mark_parent_phone_banners_completed(db_session, "usr_y")
    db_session.commit()

    full = list_active_banner_campaigns_summary(db_session, limit=1, offset=0)
    assert full["targeted_count"] == 2
    assert full["snoozed_count"] == 1
    assert full["completed_count"] == 1
    assert len(full["banners"]) == 1
    assert len(full["by_branch"]) == 2

    only_br_x = list_active_banner_campaigns_summary(db_session, branch_id="br_x")
    assert only_br_x["total"] == 1
    assert only_br_x["banners"][0]["status"] == "SNOOZED"

    only_completed = list_active_banner_campaigns_summary(db_session, status_filter="COMPLETED")
    assert only_completed["total"] == 1
    assert only_completed["banners"][0]["user_id"] == "usr_y"

    funnel = campaign_funnel(db_session, "cmp_audit")
    assert funnel["banner_delivered"] == 2
    assert funnel["banner_snoozed"] == 1
    assert funnel["banner_completed"] == 1
    assert funnel["total_dismiss_events"] == 1
