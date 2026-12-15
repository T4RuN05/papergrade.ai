"""Add re-evaluation rubric tracking, per-queue engine routing, and prior-published marks fields.

Revision ID: 20261215_29
Revises: 20261212_28
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "20261215_29"
down_revision: Union[str, Sequence[str], None] = "20261212_28"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("submissions", sa.Column("graded_rubric_version_id", sa.Text(), nullable=True))
    op.add_column("submissions", sa.Column("graded_rubric_version_num", sa.Integer(), nullable=True))
    op.add_column("submissions", sa.Column("previous_published_marks", sa.REAL(), nullable=True))
    op.add_column("submissions", sa.Column("previous_published_max_marks", sa.REAL(), nullable=True))
    op.add_column(
        "submissions",
        sa.Column("needs_republish_notification", sa.Integer(), nullable=False, server_default="0"),
    )

    op.add_column("evaluation_queue", sa.Column("evaluation_mode", sa.Text(), nullable=True))
    op.add_column("evaluation_queue", sa.Column("realtime_engine", sa.Text(), nullable=True))
    op.add_column(
        "evaluation_queue",
        sa.Column("preserve_manual_overrides", sa.Integer(), nullable=False, server_default="0"),
    )
    op.add_column(
        "evaluation_queue",
        sa.Column("force_needs_review", sa.Integer(), nullable=False, server_default="0"),
    )

    op.add_column("vertex_batch_runs", sa.Column("rubric_version_id", sa.Text(), nullable=True))
    op.add_column("vertex_batch_runs", sa.Column("rubric_version_num", sa.Integer(), nullable=True))


def downgrade() -> None:
    op.drop_column("vertex_batch_runs", "rubric_version_num")
    op.drop_column("vertex_batch_runs", "rubric_version_id")

    op.drop_column("evaluation_queue", "force_needs_review")
    op.drop_column("evaluation_queue", "preserve_manual_overrides")
    op.drop_column("evaluation_queue", "realtime_engine")
    op.drop_column("evaluation_queue", "evaluation_mode")

    op.drop_column("submissions", "needs_republish_notification")
    op.drop_column("submissions", "previous_published_max_marks")
    op.drop_column("submissions", "previous_published_marks")
    op.drop_column("submissions", "graded_rubric_version_num")
    op.drop_column("submissions", "graded_rubric_version_id")
