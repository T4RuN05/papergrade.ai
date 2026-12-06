"""Add multi-role analytics snapshots, cached AI summaries, and exams.chapter_tags.

Revision ID: 20261206_17
Revises: 20261205_16
"""

from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa

revision: str = "20261206_17"
down_revision: Union[str, Sequence[str], None] = "20261205_16"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("exams") as batch:
        batch.add_column(sa.Column("chapter_tags", sa.Text(), nullable=True))

    op.create_table(
        "exam_analytics_snapshots",
        sa.Column("id", sa.Text(), primary_key=True),
        sa.Column("exam_id", sa.Text(), sa.ForeignKey("exams.id", ondelete="CASCADE"), nullable=False),
        sa.Column("institute_id", sa.Text(), sa.ForeignKey("institutes.id", ondelete="CASCADE"), nullable=False),
        sa.Column("branch_id", sa.Text(), sa.ForeignKey("branches.id", ondelete="CASCADE"), nullable=False),
        sa.Column("batch_id", sa.Text(), sa.ForeignKey("batches.id", ondelete="SET NULL"), nullable=True),
        sa.Column("scope_key", sa.Text(), nullable=False),
        sa.Column("enrolled_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("submitted_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("mean_pct", sa.Float(), nullable=False, server_default="0.0"),
        sa.Column("median_pct", sa.Float(), nullable=False, server_default="0.0"),
        sa.Column("std_dev_pct", sa.Float(), nullable=False, server_default="0.0"),
        sa.Column("pass_pct", sa.Float(), nullable=False, server_default="0.0"),
        sa.Column("score_bands_json", sa.Text(), nullable=False),
        sa.Column("question_stats_json", sa.Text(), nullable=False),
        sa.Column("criterion_stats_json", sa.Text(), nullable=False),
        sa.Column("integrity_stats_json", sa.Text(), nullable=False),
        sa.Column("data_hash", sa.Text(), nullable=False),
        sa.Column("computed_at", sa.Text(), nullable=False),
        sa.UniqueConstraint("exam_id", "scope_key", name="uq_exam_snapshot_scope"),
    )
    op.create_index(
        "idx_eas_inst_branch",
        "exam_analytics_snapshots",
        ["institute_id", "branch_id", "computed_at"],
    )

    op.create_table(
        "analytics_ai_summaries",
        sa.Column("id", sa.Text(), primary_key=True),
        sa.Column("institute_id", sa.Text(), sa.ForeignKey("institutes.id", ondelete="CASCADE"), nullable=False),
        sa.Column("scope_type", sa.Text(), nullable=False),
        sa.Column("scope_id", sa.Text(), nullable=False),
        sa.Column("exam_id", sa.Text(), sa.ForeignKey("exams.id", ondelete="CASCADE"), nullable=True),
        sa.Column("exam_key", sa.Text(), nullable=False),
        sa.Column("lang", sa.Text(), nullable=False, server_default="en"),
        sa.Column("data_hash", sa.Text(), nullable=False),
        sa.Column("summary_json", sa.Text(), nullable=False),
        sa.Column("model_name", sa.Text(), nullable=False),
        sa.Column("generated_at", sa.Text(), nullable=False),
        sa.UniqueConstraint("scope_type", "scope_id", "exam_key", "lang", name="uq_ai_summary_key"),
    )
    op.create_index(
        "idx_ais_inst_scope",
        "analytics_ai_summaries",
        ["institute_id", "scope_type", "scope_id"],
    )


def downgrade() -> None:
    op.drop_index("idx_ais_inst_scope", table_name="analytics_ai_summaries")
    op.drop_table("analytics_ai_summaries")
    op.drop_index("idx_eas_inst_branch", table_name="exam_analytics_snapshots")
    op.drop_table("exam_analytics_snapshots")
    with op.batch_alter_table("exams") as batch:
        batch.drop_column("chapter_tags")
