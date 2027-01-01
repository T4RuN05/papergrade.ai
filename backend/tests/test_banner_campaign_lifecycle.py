"""Comprehensive tests for campaign-driven app-open banners & telemetry lifecycle."""

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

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
)
from backend.app.services.campaign_service import (
    campaign_funnel,
    freeze_audience,
    list_active_banner_campaigns_summary,
    parse_dt,
    resolve_audience,
    send_campaign_chunk,
)


@pytest.fixture
def db_factory(monkeypatch):
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)

    from contextlib import contextmanager

    @contextmanager
    def _fake_session():
        s = factory()
        try:
            yield s
        finally:
            s.close()

    monkeypatch.setattr(iss, "get_session", _fake_session)
    iss.invalidate_institute_settings_cache()
    invalidate_banner_cache()

    now = get_iso_now()
    with factory() as s:
        s.add_all(
            [
                Institute(id="inst_a", name="Inst A", code="INA", created_at=now),
                Institute(id="inst_b", name="Inst B", code="INB", created_at=now),
            ]
        )
        s.flush()
        s.add(
            InstituteSettings(
                institute_id="inst_b",
                config_json='{"parent_portal_enabled": false, "student_can_edit_parent_phone": false}',
                updated_at=now,
            )
        )
        s.add_all(
            [
                Branch(id="br_a", institute_id="inst_a", name="Branch A", code="BA", city="Mumbai", created_at=now),
                Branch(id="br_b", institute_id="inst_b", name="Branch B", code="BB", city="Pune", created_at=now),
            ]
        )
        s.flush()
        s.add_all(
            [
                Batch(id="bat_a", branch_id="br_a", name="Batch A", academic_year="2026", created_at=now, updated_at=now),
                Batch(id="bat_b", branch_id="br_b", name="Batch B", academic_year="2026", created_at=now, updated_at=now),
            ]
        )
        s.flush()
        s.add_all(
            [
                User(id="u_miss", email="miss@test.local", full_name="Missing Phone", role="STUDENT", institute_id="inst_a", branch_id="br_a", password_hash="x", is_active=1, token_version=1, created_at=now),
                User(id="u_phone", email="phone@test.local", full_name="Has Phone", role="STUDENT", institute_id="inst_a", branch_id="br_a", password_hash="x", is_active=1, token_version=1, created_at=now),
                User(id="u_linked", email="linked@test.local", full_name="Linked", role="STUDENT", institute_id="inst_a", branch_id="br_a", password_hash="x", is_active=1, token_version=1, created_at=now),
                User(id="u_dis", email="dis@test.local", full_name="Disabled Portal", role="STUDENT", institute_id="inst_b", branch_id="br_b", password_hash="x", is_active=1, token_version=1, created_at=now),
                User(id="u_par", email="par@test.local", full_name="Parent", role="PARENT", institute_id="inst_a", branch_id="br_a", password_hash="x", is_active=1, token_version=1, created_at=now),
            ]
        )
        s.flush()
        s.add_all(
            [
                Student(id="s_miss", user_id="u_miss", batch_id="bat_a", student_id_num="1", full_name="Missing Phone", roll_number="A-1", parent_phone=None, created_at=now),
                Student(id="s_phone", user_id="u_phone", batch_id="bat_a", student_id_num="2", full_name="Has Phone", roll_number="A-2", parent_phone="9876543210", created_at=now),
                Student(id="s_linked", user_id="u_linked", batch_id="bat_a", student_id_num="3", full_name="Linked", roll_number="A-3", parent_phone="9876500000", created_at=now),
                Student(id="s_dis", user_id="u_dis", batch_id="bat_b", student_id_num="4", full_name="Disabled Portal", roll_number="B-1", parent_phone=None, created_at=now),
            ]
        )
        s.flush()
        s.add(
            ParentStudent(
                id="ps_1",
                parent_user_id="u_par",
                student_id="s_linked",
                institute_id="inst_a",
                is_active=1,
                created_at=now,
            )
        )
        s.commit()

    yield factory
    iss.invalidate_institute_settings_cache()
    invalidate_banner_cache()
    engine.dispose()


def test_audience_conditions_respect_institute_settings(db_factory):
    with db_factory() as db:
        miss = resolve_audience(db, {"roles": ["STUDENT"], "condition": "MISSING_PARENT_PHONE"})
        assert miss["user_ids"] == ["u_miss"]  # u_dis excluded because parent_portal_enabled=0

        not_linked = resolve_audience(db, {"roles": ["STUDENT"], "condition": "PARENT_NOT_LINKED"})
        assert not_linked["user_ids"] == ["u_phone"]  # u_linked excluded because actively linked


def test_per_session_vs_permanent_dismissal_and_completion(db_factory):
    now = get_iso_now()
    ends_future = (datetime.now(timezone.utc) + timedelta(days=7)).isoformat()
    with db_factory() as db:
        cmp_sess = NotificationCampaign(
            id="cmp_sess",
            name="Parent Phone 7-Day",
            category="ONBOARDING",
            tier="BROADCAST",
            surface="BANNER",
            dismiss_policy="PER_SESSION",
            action_type="EDIT_PARENT_PHONE",
            banner_priority=75,
            banner_ends_at=ends_future,
            title="Add parent phone",
            body="Please add your parent number.",
            audience_json='{"roles":["STUDENT"],"condition":"MISSING_PARENT_PHONE"}',
            status="SENT",
            created_at=now,
            updated_at=now,
        )
        cmp_perm = NotificationCampaign(
            id="cmp_perm",
            name="Permanent Announcement",
            category="ANNOUNCEMENT",
            tier="BROADCAST",
            surface="BANNER",
            dismiss_policy="PERMANENT",
            action_type="LINK",
            banner_priority=40,
            title="New feature",
            body="Check it out.",
            link_url="/student/resources",
            audience_json='{"roles":["STUDENT"]}',
            status="SENT",
            created_at=now,
            updated_at=now,
        )
        db.add_all([cmp_sess, cmp_perm])
        db.flush()
        freeze_audience(db, cmp_sess)
        freeze_audience(db, cmp_perm)
        send_campaign_chunk(db, cmp_sess)
        send_campaign_chunk(db, cmp_perm)
        db.commit()

        # u_miss sees both banners ordered by priority
        b = list_banners(db, "u_miss")
        assert [x["id"] for x in b] == ["campaign:cmp_sess", "campaign:cmp_perm"]
        assert b[0]["dismiss_policy"] == "PER_SESSION"
        assert b[0]["action_type"] == "EDIT_PARENT_PHONE"

        # Record seen & click idempotently
        record_banner_seen(db, "u_miss", "campaign:cmp_sess")
        record_banner_click(db, "u_miss", "campaign:cmp_sess")

        # PER_SESSION dismiss increments dismiss_count, leaves banner_dismissed_at NULL
        d1 = dismiss_banner(db, "u_miss", "campaign:cmp_sess")
        assert d1["mode"] == "session"
        d2 = dismiss_banner(db, "u_miss", "campaign:cmp_sess")
        assert d2["mode"] == "session"

        rec_sess = db.scalar(
            select(CampaignRecipient).where(
                CampaignRecipient.campaign_id == "cmp_sess",
                CampaignRecipient.user_id == "u_miss",
            )
        )
        assert rec_sess.dismiss_count == 2
        assert rec_sess.banner_dismissed_at is None
        assert rec_sess.banner_seen_at is not None
        assert rec_sess.banner_clicked_at is not None

        # Still returned from server on next app open/session
        assert any(x["id"] == "campaign:cmp_sess" for x in list_banners(db, "u_miss"))

        # PERMANENT dismiss hides it forever on server
        d_perm = dismiss_banner(db, "u_miss", "campaign:cmp_perm")
        assert d_perm["mode"] == "permanent"
        assert not any(x["id"] == "campaign:cmp_perm" for x in list_banners(db, "u_miss"))

        # Funnel & Active Summary report real numbers (zero hardcoded 0s)
        f = campaign_funnel(db, "cmp_sess")
        assert f["banner_delivered"] == 1
        assert f["banner_seen"] == 1
        assert f["banner_clicked"] == 1
        assert f["banner_snoozed"] == 1
        assert f["banner_dismissed"] == 0
        assert f["banner_completed"] == 0
        assert f["total_dismiss_events"] == 2

        summary = list_active_banner_campaigns_summary(db)
        assert summary["active_campaigns"] == 2
        assert summary["snoozed_count"] == 1
        assert summary["dismissed_count"] == 1

        # Student saves parent phone -> auto-completes EDIT_PARENT_PHONE banner
        completed = mark_parent_phone_banners_completed(db, "u_miss")
        db.commit()
        assert completed == 1
        assert not any(x["id"] == "campaign:cmp_sess" for x in list_banners(db, "u_miss"))

        f_after = campaign_funnel(db, "cmp_sess")
        assert f_after["banner_completed"] == 1
        assert f_after["banner_snoozed"] == 0


def test_banner_expiry_uses_ist_parse_dt(db_factory):
    # Naive datetime-local strings are IST (+05:30), never UTC
    ist_str = "2027-01-01T12:00"
    parsed = parse_dt(ist_str)
    assert parsed == datetime(2027, 1, 1, 6, 30, tzinfo=timezone.utc)

    now = get_iso_now()
    expired = (datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat()
    with db_factory() as db:
        cmp_exp = NotificationCampaign(
            id="cmp_exp",
            name="Expired Banner",
            category="ANNOUNCEMENT",
            tier="BROADCAST",
            surface="BANNER",
            dismiss_policy="PER_SESSION",
            action_type="LINK",
            banner_priority=50,
            banner_ends_at=expired,
            title="Expired",
            body="Should not appear.",
            audience_json='{"roles":["STUDENT"]}',
            status="SENT",
            created_at=now,
            updated_at=now,
        )
        db.add(cmp_exp)
        db.flush()
        freeze_audience(db, cmp_exp)
        send_campaign_chunk(db, cmp_exp)
        db.commit()

        assert list_banners(db, "u_miss") == []
        summary = list_active_banner_campaigns_summary(db)
        assert summary["active_campaigns"] == 0
