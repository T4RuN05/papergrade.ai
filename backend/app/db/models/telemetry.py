from __future__ import annotations

import uuid
from typing import TYPE_CHECKING, Optional
from sqlalchemy import Text, Integer, ForeignKey, Index, REAL, UniqueConstraint, desc
from sqlalchemy.orm import Mapped, mapped_column, relationship
from backend.app.db.base import Base, TimestampMixin, UpdatedTimestampMixin, get_iso_now

if TYPE_CHECKING:
    from backend.app.db.models.auth import User
    from backend.app.db.models.tenancy import Branch
    from backend.app.db.models.academic import Exam
    from backend.app.db.models.grading import Submission


class Notification(Base, TimestampMixin):
    """In-app alert notification dispatched to target user."""
    __tablename__ = "notifications"
    __table_args__ = (
        Index("idx_notif_user", "user_id"),
        Index("idx_notif_user_created", "user_id", desc("created_at")),
        Index("idx_notif_user_unread", "user_id", "is_read"),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True, default=lambda: f"notif_{uuid.uuid4().hex[:12]}")
    user_id: Mapped[str] = mapped_column(Text, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    type: Mapped[str] = mapped_column(Text, nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    link_url: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    is_read: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # Campaign projection: set only when the row was written by a campaign fan-out.
    campaign_id: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    category: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    # Relationships
    user: Mapped["User"] = relationship("User", back_populates="notifications")


class PushSubscription(Base, TimestampMixin):
    """Browser VAPID web push subscription registration."""
    __tablename__ = "push_subscriptions"
    __table_args__ = (
        Index("idx_push_subs_user", "user_id"),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True, default=lambda: f"sub_{uuid.uuid4().hex[:12]}")
    user_id: Mapped[str] = mapped_column(Text, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    endpoint: Mapped[str] = mapped_column(Text, unique=True, nullable=False)
    p256dh: Mapped[str] = mapped_column(Text, nullable=False)
    auth: Mapped[str] = mapped_column(Text, nullable=False)
    user_agent: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    # Relationships
    user: Mapped["User"] = relationship("User", back_populates="push_subscriptions")


class TechnicalReport(Base, UpdatedTimestampMixin):
    """System issue or bug report filed by students or teachers."""
    __tablename__ = "technical_reports"
    __table_args__ = (
        Index("idx_tech_rep_user", "user_id"),
        Index("idx_tech_rep_branch", "branch_id"),
        Index("idx_tech_rep_status", "status"),
        Index("idx_tech_rep_origin", "origin"),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True, default=lambda: f"tr_{uuid.uuid4().hex[:12]}")
    user_id: Mapped[str] = mapped_column(Text, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    user_role: Mapped[str] = mapped_column(Text, nullable=False)
    user_name: Mapped[str] = mapped_column(Text, nullable=False)
    user_email: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    user_roll: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    branch_id: Mapped[Optional[str]] = mapped_column(Text, ForeignKey("branches.id", ondelete="SET NULL"), nullable=True)
    institute_id: Mapped[Optional[str]] = mapped_column(Text, ForeignKey("institutes.id", ondelete="SET NULL"), nullable=True)
    category: Mapped[str] = mapped_column(Text, nullable=False)
    subcategory: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    origin: Mapped[str] = mapped_column(Text, nullable=False, default="GENERAL", server_default="GENERAL")
    dedupe_key: Mapped[Optional[str]] = mapped_column(Text, unique=True, nullable=True)
    subject: Mapped[str] = mapped_column(Text, nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    screenshots_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    status: Mapped[str] = mapped_column(Text, nullable=False, default="OPEN")
    admin_notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    resolved_by: Mapped[Optional[str]] = mapped_column(Text, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    resolved_at: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    # Relationships
    user: Mapped["User"] = relationship("User", foreign_keys=[user_id])
    resolver: Mapped[Optional["User"]] = relationship("User", foreign_keys=[resolved_by])
    branch: Mapped[Optional["Branch"]] = relationship("Branch")


class TechnicalReportContext(Base, TimestampMixin):
    """Immutable conversation evidence captured when an AI answer is reported.

    Internal only: the raw chat/session/message ids in this row are never returned
    by the public report APIs and never rendered in the UI.
    """
    __tablename__ = "technical_report_contexts"

    report_id: Mapped[str] = mapped_column(
        Text,
        ForeignKey("technical_reports.id", ondelete="CASCADE"),
        primary_key=True,
    )
    reference_type: Mapped[str] = mapped_column(Text, nullable=False)
    chat_session_id: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    user_message_id: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    assistant_message_id: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    turn_index: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    snapshot_json: Mapped[str] = mapped_column(Text, nullable=False)



class AuditLog(Base):
    """Immutable audit trail for manual score corrections and policy overrides."""
    __tablename__ = "audit_logs"
    __table_args__ = (
        Index("idx_audit_resource", "resource_type", "resource_id"),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True, default=lambda: f"audit_{uuid.uuid4().hex[:12]}")
    user_id: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    submission_id: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    answer_id: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    field_name: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    old_value: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    new_value: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    edited_by: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    action: Mapped[Optional[str]] = mapped_column(Text, default="MANUAL_EDIT")
    resource_type: Mapped[Optional[str]] = mapped_column(Text, default="ANSWER")
    resource_id: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    details_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    ip_address: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[str] = mapped_column(Text, nullable=False, default=get_iso_now)


class ApiUsageEvent(Base):
    """Telemetry instrumentation recording token count and costs per Gemini inference call."""
    __tablename__ = "api_usage_events"
    __table_args__ = (
        Index("idx_api_usage_exam", "exam_id"),
        Index("idx_api_usage_batch", "batch_id"),
        Index("idx_api_usage_timestamp", "timestamp"),
        Index(
            "uq_api_usage_provider_request",
            "provider_job_name",
            "provider_request_key",
            unique=True,
        ),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True, default=lambda: f"use_{uuid.uuid4().hex[:12]}")
    timestamp: Mapped[str] = mapped_column(Text, nullable=False, default=get_iso_now)
    exam_id: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    batch_id: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    submission_id: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    provider_job_name: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    provider_request_key: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    provider_location: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    request_purpose: Mapped[str] = mapped_column(Text, nullable=False)
    model_name: Mapped[str] = mapped_column(Text, nullable=False)
    api_key_masked: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    input_tokens: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    output_tokens: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    total_tokens: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    thinking_tokens: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    cached_tokens: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    duration_ms: Mapped[int] = mapped_column(Integer, nullable=False)
    page_count: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    file_size_bytes: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    success: Mapped[int] = mapped_column(Integer, nullable=False)
    http_status: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    error_code: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    retry_attempt: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    estimated_cost_usd: Mapped[Optional[float]] = mapped_column(REAL, nullable=True)
    pricing_version: Mapped[str] = mapped_column(Text, nullable=False)
    is_mock: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    is_paid_tier: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")


class UserQuotaSetting(Base):
    """Dynamic rate limit configuration controlling Gemini request rates."""
    __tablename__ = "user_quota_settings"

    id: Mapped[str] = mapped_column(Text, primary_key=True, default="default")
    rpm_limit: Mapped[int] = mapped_column(Integer, nullable=False, default=15)
    tpm_limit: Mapped[int] = mapped_column(Integer, nullable=False, default=1000000)
    rpd_limit: Mapped[int] = mapped_column(Integer, nullable=False, default=1500)
    updated_at: Mapped[str] = mapped_column(Text, nullable=False, default=get_iso_now)


class ExperimentBenchmark(Base, TimestampMixin):
    """Ground truth evaluation benchmark records for accuracy evaluation."""
    __tablename__ = "experiment_benchmarks"
    __table_args__ = (
        Index("idx_exp_bench_exam", "exam_id"),
        Index("idx_exp_bench_sub", "submission_id"),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True, default=lambda: f"bm_{uuid.uuid4().hex[:12]}")
    exam_id: Mapped[str] = mapped_column(Text, ForeignKey("exams.id", ondelete="CASCADE"), nullable=False)
    submission_id: Mapped[str] = mapped_column(Text, ForeignKey("submissions.id", ondelete="CASCADE"), nullable=False)
    ground_truth_marks: Mapped[Optional[float]] = mapped_column(REAL, nullable=True)
    ground_truth_answers_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    transcription_accepted: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, default=1)
    mapping_correct: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, default=1)
    box_accepted: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, default=1)
    marks_matched: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, default=1)
    explanation_sufficient: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, default=1)
    manual_intervention_required: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, default=0)
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)


class EmailLog(Base):
    """Audit trail for every transactional email dispatched through Brevo (outgoing)
    and every contact/pilot-inquiry form submission received (incoming)."""
    __tablename__ = "email_logs"
    __table_args__ = (
        Index("idx_email_log_direction", "direction"),
        Index("idx_email_log_type", "email_type"),
        Index("idx_email_log_status", "status"),
        Index("idx_email_log_created", "created_at"),
        Index("idx_email_log_to_email", "to_email"),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True, default=lambda: f"email_{uuid.uuid4().hex[:12]}")
    direction: Mapped[str] = mapped_column(Text, nullable=False)          # OUTGOING | INCOMING
    email_type: Mapped[str] = mapped_column(Text, nullable=False)         # OTP | ADMIN_ISSUE_ALERT | ISSUE_RESOLVED | SECURITY_LINK | PILOT_INQUIRY | PILOT_ACK | CONTACT_ADMIN | CONTACT_ACK
    to_email: Mapped[str] = mapped_column(Text, nullable=False)
    to_name: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    from_email: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    subject: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False)             # SENT | FAILED | SKIPPED | MOCK
    brevo_status_code: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    error_detail: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    related_user_id: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    related_resource_type: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    related_resource_id: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    institute_name: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    branch_name: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[str] = mapped_column(Text, nullable=False, default=get_iso_now)


class NotificationCampaign(Base, UpdatedTimestampMixin):
    """Root-admin authored broadcast campaign targeting a frozen audience snapshot.

    Status machine:
        DRAFT -> SCHEDULED -> SENDING -> SENT
        DRAFT -> CANCELLED, SCHEDULED -> CANCELLED, SENDING -> PAUSED -> SENDING
    """
    __tablename__ = "notification_campaigns"
    __table_args__ = (
        Index("idx_campaign_status_schedule", "status", "schedule_at"),
        Index("idx_campaign_institute", "institute_id"),
        Index("idx_campaign_created", desc("created_at")),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True, default=lambda: f"cmp_{uuid.uuid4().hex[:12]}")
    institute_id: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    branch_id: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    category: Mapped[str] = mapped_column(Text, nullable=False)
    tier: Mapped[str] = mapped_column(Text, nullable=False, default="BROADCAST")
    channels_json: Mapped[str] = mapped_column(Text, nullable=False, default='["inapp", "push"]')
    # Delivery surface: STANDARD (in-app + push), BANNER (banner only), BOTH.
    surface: Mapped[str] = mapped_column(Text, nullable=False, default="STANDARD")
    dismiss_policy: Mapped[str] = mapped_column(
        Text, nullable=False, default="PERMANENT", server_default="PERMANENT"
    )
    action_type: Mapped[str] = mapped_column(
        Text, nullable=False, default="LINK", server_default="LINK"
    )
    banner_priority: Mapped[int] = mapped_column(Integer, nullable=False, default=40)
    banner_ends_at: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    title: Mapped[str] = mapped_column(Text, nullable=False, default="")
    body: Mapped[str] = mapped_column(Text, nullable=False, default="")
    image_url: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    link_url: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    audience_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    audience_count: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    status: Mapped[str] = mapped_column(Text, nullable=False, default="DRAFT")
    schedule_at: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    timezone: Mapped[str] = mapped_column(Text, nullable=False, default="Asia/Kolkata")
    idempotency_key: Mapped[Optional[str]] = mapped_column(Text, nullable=True, unique=True)
    created_by: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    approved_by: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    approved_at: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    started_at: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    completed_at: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    locked_by: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    locked_until: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    sent_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    skipped_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    failed_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


class CampaignRecipient(Base, TimestampMixin):
    """Per-recipient delivery ledger. The system of record for 'did X get it?'."""
    __tablename__ = "campaign_recipients"
    __table_args__ = (
        UniqueConstraint("campaign_id", "user_id", name="uq_campaign_recipient"),
        Index("idx_recipient_campaign_status", "campaign_id", "status"),
        Index("idx_recipient_user_sent", "user_id", "sent_at"),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True, default=lambda: f"cr_{uuid.uuid4().hex[:12]}")
    campaign_id: Mapped[str] = mapped_column(
        Text, ForeignKey("notification_campaigns.id", ondelete="CASCADE"), nullable=False
    )
    user_id: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, default="PENDING")
    skip_reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    push_status: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    notification_id: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    sent_at: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    banner_seen_at: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    banner_clicked_at: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    banner_completed_at: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    last_dismissed_at: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    dismiss_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    banner_dismissed_at: Mapped[Optional[str]] = mapped_column(Text, nullable=True)


class CampaignMedia(Base, TimestampMixin):
    """Reusable banner image uploaded to R2 for notification campaigns."""
    __tablename__ = "campaign_media"
    __table_args__ = (
        Index("idx_campaign_media_created", desc("created_at")),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True, default=lambda: f"cm_{uuid.uuid4().hex[:12]}")
    storage_key: Mapped[str] = mapped_column(Text, nullable=False)
    filename: Mapped[str] = mapped_column(Text, nullable=False)
    content_type: Mapped[str] = mapped_column(Text, nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    width: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    height: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    uploaded_by: Mapped[Optional[str]] = mapped_column(Text, nullable=True)


__all__ = [
    "Notification",
    "PushSubscription",
    "NotificationCampaign",
    "CampaignRecipient",
    "CampaignMedia",
    "TechnicalReport",
    "TechnicalReportContext",
    "AuditLog",
    "ApiUsageEvent",
    "UserQuotaSetting",
    "ExperimentBenchmark",
    "EmailLog",
]
