"""Banner resolver tests (local SQLite only)."""

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.app.db.base import Base, get_iso_now
from backend.app.db.models import (
    Batch,
    Branch,
    CampaignRecipient,
    Institute,
    Notification,
    NotificationCampaign,
    ParentStudent,
    Student,
    User,
)
from backend.app.services.banner_service import (
    dismiss_banner,
    invalidate_banner_cache,
    list_banners,
    list_live_student_banners_audit,
    resolve_campaign_banners,
    resolve_notification_banners,
    resolve_state_banners,
)


@pytest.fixture()
def db_session():
    invalidate_banner_cache()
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


def _seed(db, parent_phone="9876543210"):
    db.add(Institute(id="inst_x", name="Test Institute", code="TX"))
    db.add(
        Branch(
            id="br_x",
            institute_id="inst_x",
            name="Borivali",
            code="BX",
            city="Mumbai",
            last_roll_sequence=0,
        )
    )
    db.add(Batch(id="batch_x", branch_id="br_x", name="11th CET", academic_year="2026"))
    db.add(
        User(
            id="usr_x",
            institute_id="inst_x",
            role="STUDENT",
            full_name="Test Student",
            is_active=1,
            token_version=1,
        )
    )
    db.add(
        Student(
            id="stu_x",
            batch_id="batch_x",
            user_id="usr_x",
            student_id_num="100",
            roll_number="C25-BVI-100",
            full_name="Test Student",
            parent_phone=parent_phone,
            account_claimed=1,
        )
    )
    db.commit()


def _campaign(db, *, surface="BANNER", status="SENT", cmp_id="cmp_x"):
    campaign = NotificationCampaign(
        id=cmp_id,
        institute_id="inst_x",
        name="Parent drive",
        category="ONBOARDING",
        tier="BROADCAST",
        channels_json='["banner"]',
        surface=surface,
        banner_priority=55,
        title="Parent Portal is live",
        body="Ask your parent to sign in with your roll number.",
        audience_json="{}",
        status=status,
        created_at=get_iso_now(),
        updated_at=get_iso_now(),
    )
    db.add(campaign)
    db.add(
        CampaignRecipient(
            id=f"cr_{cmp_id}",
            campaign_id=cmp_id,
            user_id="usr_x",
            status="BANNER_READY" if surface == "BANNER" else "INAPP_WRITTEN",
        )
    )
    db.commit()
    return campaign


def test_state_banner_suppressed_once_parent_phone_is_present(db_session):
    _seed(db_session)
    assert resolve_state_banners(db_session, "usr_x") == []


def test_state_banner_disappears_once_parent_is_linked(db_session):
    _seed(db_session)
    db_session.add(
        ParentStudent(
            id="ps_x",
            parent_user_id="usr_parent",
            student_id="stu_x",
            institute_id="inst_x",
            is_active=1,
        )
    )
    db_session.commit()
    assert resolve_state_banners(db_session, "usr_x") == []


def test_state_banner_for_missing_number(db_session):
    _seed(db_session, parent_phone=None)
    banners = resolve_state_banners(db_session, "usr_x")
    assert len(banners) == 1
    assert banners[0]["kind"] == "PARENT_PHONE_MISSING"


def test_campaign_banner_only_for_banner_surfaces(db_session):
    _seed(db_session)
    _campaign(db_session, surface="BANNER")
    assert len(resolve_campaign_banners(db_session, "usr_x")) == 1

    _campaign(db_session, surface="STANDARD", cmp_id="cmp_standard")
    # The STANDARD campaign is not a banner.
    banners = resolve_campaign_banners(db_session, "usr_x")
    ids = {b["id"] for b in banners}
    assert "campaign:cmp_x" in ids
    assert "campaign:cmp_standard" not in ids


def test_campaign_banner_dismissal_persists(db_session):
    _seed(db_session)
    _campaign(db_session, surface="BANNER")
    result = dismiss_banner(db_session, "usr_x", "campaign:cmp_x")
    assert result["status"] == "dismissed"
    assert resolve_campaign_banners(db_session, "usr_x") == []


def test_notifications_do_not_become_banners(db_session):
    _seed(db_session)
    db_session.add(
        Notification(
            id="notif_x",
            user_id="usr_x",
            type="REVALUATION_WINDOW_OPEN",
            title="Window reopened",
            message="Your revaluation window is open again.",
            link_url="/student/revaluation",
            is_read=0,
            created_at=get_iso_now(),
        )
    )
    db_session.commit()

    assert resolve_notification_banners(db_session, "usr_x") == []
    assert list_banners(db_session, "usr_x") == []


def test_old_notifications_do_not_become_banners(db_session):
    _seed(db_session)
    old = (datetime.now(timezone.utc) - timedelta(days=30)).isoformat()
    db_session.add(
        Notification(
            id="notif_old",
            user_id="usr_x",
            type="EXAM_PUBLISHED",
            title="Old exam",
            message="Old",
            is_read=0,
            created_at=old,
        )
    )
    db_session.commit()
    assert resolve_notification_banners(db_session, "usr_x") == []


def test_merged_queue_is_priority_ordered(db_session):
    _seed(db_session)
    _campaign(db_session, surface="BANNER")
    db_session.add(
        Notification(
            id="notif_high",
            user_id="usr_x",
            type="PASSWORD_RESET_APPROVED",
            title="Password reset approved",
            message="Approved",
            is_read=0,
            created_at=get_iso_now(),
        )
    )
    db_session.commit()

    # Use missing parent_phone so STATE banner is also included in priority ordering
    from backend.app.db.models import Student
    stu = db_session.get(Student, "stu_x")
    stu.parent_phone = None
    db_session.commit()

    banners = list_banners(db_session, "usr_x")
    priorities = [b["priority"] for b in banners]
    assert priorities == sorted(priorities, reverse=True)
    kinds = [b["kind"] for b in banners]
    assert "PARENT_PHONE_MISSING" in kinds
    assert "PASSWORD_RESET_APPROVED" not in kinds
    assert banners[-1]["id"] == "campaign:cmp_x"


# --- Campaign surface delivery (no inbox row, no push for BANNER only) --------


def _make_pending(db, cmp_id):
    recipient = db.scalar(
        select(CampaignRecipient).where(CampaignRecipient.campaign_id == cmp_id)
    )
    recipient.status = "PENDING"
    db.commit()
    return recipient


def test_banner_surface_campaign_writes_no_notification_and_no_push(db_session, monkeypatch):
    _seed(db_session)
    campaign = _campaign(db_session, surface="BANNER", status="SENT", cmp_id="cmp_banner_send")
    recipient = _make_pending(db_session, "cmp_banner_send")

    from backend.app.services import campaign_service

    pushes = {"calls": 0}

    def _push(*args, **kwargs):
        pushes["calls"] += 1
        return {"sent": 0, "failed": 0, "expired": 0, "no_subscription": 0, "per_user": {}}

    monkeypatch.setattr(campaign_service, "dispatch_webpush_for_campaign", _push)

    result = campaign_service.send_campaign_chunk(db_session, campaign, limit=10)
    db_session.commit()
    db_session.refresh(recipient)

    assert result["delivered"] == 1
    assert pushes["calls"] == 0
    assert db_session.scalar(select(func.count(Notification.id))) == 0
    assert recipient.status == "BANNER_READY"
    assert recipient.notification_id is None


def test_funnel_reports_banner_delivered_and_dismissed(db_session):
    _seed(db_session)
    _campaign(db_session, surface="BANNER", status="SENT", cmp_id="cmp_funnel")

    from backend.app.services.campaign_service import campaign_funnel

    funnel = campaign_funnel(db_session, "cmp_funnel")
    assert funnel["banner_delivered"] == 1
    assert funnel["banner_dismissed"] == 0

    dismiss_banner(db_session, "usr_x", "campaign:cmp_funnel")
    funnel = campaign_funnel(db_session, "cmp_funnel")
    assert funnel["banner_delivered"] == 1
    assert funnel["banner_dismissed"] == 1


def test_funnel_has_no_banner_counts_for_standard_surface(db_session):
    _seed(db_session)
    _campaign(db_session, surface="STANDARD", status="SENT", cmp_id="cmp_standard_funnel")

    from backend.app.services.campaign_service import campaign_funnel

    funnel = campaign_funnel(db_session, "cmp_standard_funnel")
    assert funnel["banner_delivered"] == 0
    assert funnel["banner_dismissed"] == 0


def test_both_surface_campaign_writes_inbox_row_once(db_session, monkeypatch):
    _seed(db_session)
    campaign = _campaign(db_session, surface="BOTH", status="SENT", cmp_id="cmp_both_send")
    _make_pending(db_session, "cmp_both_send")

    from backend.app.services import campaign_service

    monkeypatch.setattr(
        campaign_service,
        "dispatch_webpush_for_campaign",
        lambda *a, **k: {"sent": 0, "failed": 0, "expired": 0, "no_subscription": 0, "per_user": {}},
    )

    campaign_service.send_campaign_chunk(db_session, campaign, limit=10)
    db_session.commit()

    rows = db_session.scalars(select(Notification)).all()
    assert len(rows) == 1
    assert rows[0].campaign_id == "cmp_both_send"
    assert resolve_campaign_banners(db_session, "usr_x")[0]["id"] == "campaign:cmp_both_send"


def test_live_student_banners_audit_surfaces_state_and_notifications(db_session):
    _seed(db_session, parent_phone=None)
    now = datetime.now(timezone.utc)
    db_session.add(
        Notification(
            id="n_unread",
            user_id="usr_x",
            type="RESULT_PUBLISHED",
            title="Results out",
            message="Your Physics test is graded.",
            is_read=0,
            created_at=now.isoformat(),
        )
    )
    db_session.add(
        Notification(
            id="n_read",
            user_id="usr_x",
            type="REVALUATION_DECIDED",
            title="Revaluation decided",
            message="Reviewed.",
            is_read=1,
            created_at=(now - timedelta(hours=1)).isoformat(),
        )
    )
    db_session.commit()

    audit = list_live_student_banners_audit(db_session)
    assert audit["total"] == 1
    assert audit["active_count"] == 1
    assert audit["dismissed_count"] == 0

    assert len(audit["by_branch"]) == 1
    br = audit["by_branch"][0]
    assert br["branch_id"] == "br_x"
    assert br["state_active"] == 1
    assert br["notification_active"] == 0
    assert br["notification_dismissed"] == 0
    assert br["total_active"] == 1

    by_kind = {item["kind"]: item for item in audit["banners"]}
    assert by_kind["PARENT_PHONE_MISSING"]["source"] == "STATE"
    assert by_kind["PARENT_PHONE_MISSING"]["dismissed"] is False
    assert by_kind["PARENT_PHONE_MISSING"]["dismiss_scope"] == "CLIENT_24H"
    assert "RESULT_PUBLISHED" not in by_kind
    assert "REVALUATION_DECIDED" not in by_kind

    page_1 = list_live_student_banners_audit(db_session, limit=1, offset=0)
    page_2 = list_live_student_banners_audit(db_session, limit=1, offset=1)
    assert page_1["total"] == 1
    assert len(page_1["banners"]) == 1
    assert page_2["total"] == 1
    assert len(page_2["banners"]) == 0


def test_duplicate_parent_phone_campaign_banner_excluded_when_missing(db_session):
    _seed(db_session, parent_phone=None)
    _campaign(
        db_session,
        surface="BANNER",
        cmp_id="cmp_parent_phone_missing",
    )
    banners = list_banners(db_session, "usr_x")
    assert len(banners) == 1
    assert banners[0]["source"] == "STATE"
    assert banners[0]["id"] == "state:parent_phone_missing:stu_x"
    assert banners[0]["link_url"] == "/help/parent/parent-sign-in-and-linking"


def test_duplicate_parent_phone_campaign_banner_hidden_when_phone_or_link_present(db_session):
    _seed(db_session, parent_phone="9876543210")
    _campaign(
        db_session,
        surface="BANNER",
        cmp_id="cmp_parent_phone_missing",
    )
    assert list_banners(db_session, "usr_x") == []


def test_custom_campaign_with_parent_manual_link_deduped_behind_state_banner(db_session):
    _seed(db_session, parent_phone=None)
    _campaign(
        db_session,
        surface="BANNER",
        cmp_id="cmp_custom_parent_help",
    )
    row = db_session.get(NotificationCampaign, "cmp_custom_parent_help")
    row.link_url = "/help/parent/parent-sign-in-and-linking"
    db_session.commit()

    banners = list_banners(db_session, "usr_x")
    assert len(banners) == 1
    assert banners[0]["source"] == "STATE"
    assert banners[0]["id"] == "state:parent_phone_missing:stu_x"
