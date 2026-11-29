"""add ai_studio_batch_runs table for the free AI Studio batch path

Revision ID: 20261129_08
Revises: 20261129_07
Create Date: 2026-11-29 18:30:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = "20261129_08"
down_revision: Union[str, Sequence[str], None] = "20261129_06"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "ai_studio_batch_runs",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("exam_id", sa.Text(), sa.ForeignKey("exams.id", ondelete="CASCADE"), nullable=False),
        sa.Column("model_name", sa.Text(), nullable=False),
        sa.Column("provider_job_name", sa.Text(), nullable=True),
        sa.Column("status", sa.Text(), nullable=False, server_default="STAGING"),
        sa.Column("submitted_at", sa.Text(), nullable=True),
        sa.Column("completed_at", sa.Text(), nullable=True),
        sa.Column("failed_request_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_google_status", sa.Text(), nullable=True),
        sa.Column("request_keys_json", sa.Text(), nullable=False),
        sa.Column("rubric_json", sa.Text(), nullable=False),
        sa.Column("batch_ids_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("result_payload_json", sa.Text(), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("created_at", sa.Text(), nullable=True),
        sa.Column("updated_at", sa.Text(), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("provider_job_name"),
        sa.Index("idx_ai_studio_batch_runs_exam", "exam_id"),
    )


def downgrade() -> None:
    op.drop_index("idx_ai_studio_batch_runs_exam", table_name="ai_studio_batch_runs")
    op.drop_table("ai_studio_batch_runs")
