"""Durable run state for the free-tier AI Studio (Gemini Developer API) batch path."""

from typing import Optional

from sqlalchemy import ForeignKey, Index, Integer, Text
from sqlalchemy.orm import Mapped, mapped_column

from backend.app.db.base import Base, UpdatedTimestampMixin


class AIStudioBatchRun(Base, UpdatedTimestampMixin):
    """Provider job state and request-to-submission mapping for AI Studio Batch.

    Kept separate from ``vertex_batch_runs`` on purpose: this surface has no GCS
    input/output URIs and no project or location, so sharing the table would make
    every column nullable and the audit trail ambiguous.
    """
    __tablename__ = "ai_studio_batch_runs"
    __table_args__ = (
        Index("idx_ai_studio_batch_runs_status", "status"),
        Index("idx_ai_studio_batch_runs_exam", "exam_id"),
        Index("idx_ai_studio_batch_runs_provider_job", "provider_job_name", unique=True),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    exam_id: Mapped[str] = mapped_column(
        Text, ForeignKey("exams.id", ondelete="CASCADE"), nullable=False
    )
    status: Mapped[str] = mapped_column(Text, nullable=False, default="STAGING")
    provider_job_name: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    model_name: Mapped[str] = mapped_column(Text, nullable=False)
    compact_output: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    request_keys_json: Mapped[str] = mapped_column(Text, nullable=False)
    rubric_json: Mapped[str] = mapped_column(Text, nullable=False)
    batch_ids_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    last_error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    submitted_at: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    completed_at: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
