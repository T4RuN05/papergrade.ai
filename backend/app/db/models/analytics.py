"""SQLAlchemy 2.0 ORM Models for Multi-Role Analytics & Cached AI Overviews."""

from typing import Optional
from sqlalchemy import Float, ForeignKey, Index, Integer, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from backend.app.db.base import Base


class ExamAnalyticsSnapshot(Base):
    """Precomputed, immutable-until-invalidated exam & batch analytics snapshot."""

    __tablename__ = "exam_analytics_snapshots"
    __table_args__ = (
        UniqueConstraint("exam_id", "scope_key", name="uq_exam_snapshot_scope"),
        Index("idx_eas_inst_branch", "institute_id", "branch_id", "computed_at"),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    exam_id: Mapped[str] = mapped_column(ForeignKey("exams.id", ondelete="CASCADE"), nullable=False)
    institute_id: Mapped[str] = mapped_column(ForeignKey("institutes.id", ondelete="CASCADE"), nullable=False)
    branch_id: Mapped[str] = mapped_column(ForeignKey("branches.id", ondelete="CASCADE"), nullable=False)
    batch_id: Mapped[Optional[str]] = mapped_column(ForeignKey("batches.id", ondelete="SET NULL"), nullable=True)
    scope_key: Mapped[str] = mapped_column(Text, nullable=False)  # 'ALL' or batch_id
    enrolled_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    submitted_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    mean_pct: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    median_pct: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    std_dev_pct: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    pass_pct: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    score_bands_json: Mapped[str] = mapped_column(Text, nullable=False)
    question_stats_json: Mapped[str] = mapped_column(Text, nullable=False)
    criterion_stats_json: Mapped[str] = mapped_column(Text, nullable=False)
    integrity_stats_json: Mapped[str] = mapped_column(Text, nullable=False)
    topic_snapshot_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    data_hash: Mapped[str] = mapped_column(Text, nullable=False)
    computed_at: Mapped[str] = mapped_column(Text, nullable=False)


class AnalyticsAiSummary(Base):
    """Layer 2 hash-cached AI Overview briefings (never regenerates if data_hash matches)."""

    __tablename__ = "analytics_ai_summaries"
    __table_args__ = (
        UniqueConstraint("scope_type", "scope_id", "exam_key", "lang", name="uq_ai_summary_key"),
        Index("idx_ais_inst_scope", "institute_id", "scope_type", "scope_id"),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    institute_id: Mapped[str] = mapped_column(ForeignKey("institutes.id", ondelete="CASCADE"), nullable=False)
    scope_type: Mapped[str] = mapped_column(Text, nullable=False)
    scope_id: Mapped[str] = mapped_column(Text, nullable=False)
    exam_id: Mapped[Optional[str]] = mapped_column(ForeignKey("exams.id", ondelete="CASCADE"), nullable=True)
    exam_key: Mapped[str] = mapped_column(Text, nullable=False)  # 'ALL' or exam_id
    lang: Mapped[str] = mapped_column(Text, nullable=False, default="en")
    data_hash: Mapped[str] = mapped_column(Text, nullable=False)
    summary_json: Mapped[str] = mapped_column(Text, nullable=False)
    model_name: Mapped[str] = mapped_column(Text, nullable=False)
    generated_at: Mapped[str] = mapped_column(Text, nullable=False)


class ExamQuestionTopic(Base):
    """Canonical curriculum chapter & subtopic mapping per exam question."""

    __tablename__ = "exam_question_topics"
    __table_args__ = (
        UniqueConstraint("exam_id", "question_id", name="uq_exam_question_topic"),
        Index("idx_eqt_exam_chapter", "exam_id", "chapter_name"),
        Index("idx_eqt_subject_chapter", "subject", "chapter_name"),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    exam_id: Mapped[str] = mapped_column(ForeignKey("exams.id", ondelete="CASCADE"), nullable=False)
    question_id: Mapped[str] = mapped_column(Text, nullable=False)
    subject: Mapped[str] = mapped_column(Text, nullable=False, default="")
    book_title: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    chapter_name: Mapped[str] = mapped_column(Text, nullable=False)
    subtopic: Mapped[str] = mapped_column(Text, nullable=False, default="")
    textbook_pages: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    confidence: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    source: Mapped[str] = mapped_column(Text, nullable=False, default="AI_VECTOR")
    updated_at: Mapped[str] = mapped_column(Text, nullable=False)

