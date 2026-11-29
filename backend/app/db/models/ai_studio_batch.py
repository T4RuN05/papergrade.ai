import uuid
from typing import Optional, List
from sqlalchemy import String, Text, Integer, Float, ForeignKey, Index
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.app.db.base import Base, TimestampMixin, UpdatedTimestampMixin, get_iso_now


class AIStudioBatchRun(Base, UpdatedTimestampMixin):
    """Durable provider-job state and request-to-submission mapping for the
    free Gemini AI Studio Batch API (``batches.create`` / ``batchGenerateContent``)."""

    __tablename__ = "ai_studio_batch_runs"
    __table_args__ = (
        Index("idx_ai_studio_batch_runs_exam", "exam_id"),
        Index("idx_ai_studio_batch_runs_provider_job", "provider_job_name", unique=True),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True, default=lambda: f"ai_b_{uuid.uuid4().hex[:12]}")
    exam_id: Mapped[str] = mapped_column(Text, ForeignKey("exams.id", ondelete="CASCADE"), nullable=False)
    model_name: Mapped[str] = mapped_column(Text, nullable=False)
    provider_job_name: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(Text, nullable=False, default="STAGING")
    submitted_at: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    completed_at: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    failed_request_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_google_status: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    request_keys_json: Mapped[str] = mapped_column(Text, nullable=False)
    rubric_json: Mapped[str] = mapped_column(Text, nullable=False)
    batch_ids_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    result_payload_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    last_error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    # Relationships
    exam: Mapped["Exam"] = relationship("Exam", back_populates="ai_studio_batch_runs")
