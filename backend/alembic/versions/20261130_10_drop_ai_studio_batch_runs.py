"""Drop the ai_studio_batch_runs table left over from the retired AI Studio path.

The AI Studio Batch mode was removed because the Gemini Batch API is paid-tier
only. The table is no longer read or written by the application, so this
revision takes it out of the schema. The downgrade recreates the schema defined
by 20261129_09 so the change stays reversible.
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = "20261130_10"
down_revision: Union[str, Sequence[str], None] = "20261129_09"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.drop_table("ai_studio_batch_runs")


def downgrade() -> None:
    op.create_table(
        "ai_studio_batch_runs",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("exam_id", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("provider_job_name", sa.Text(), nullable=True),
        sa.Column("model_name", sa.Text(), nullable=False),
        sa.Column("compact_output", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("request_keys_json", sa.Text(), nullable=False),
        sa.Column("rubric_json", sa.Text(), nullable=False),
        sa.Column("batch_ids_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("submitted_at", sa.Text(), nullable=True),
        sa.Column("completed_at", sa.Text(), nullable=True),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.Column("updated_at", sa.Text(), nullable=False),
        sa.ForeignKeyConstraint(["exam_id"], ["exams.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "idx_ai_studio_batch_runs_status", "ai_studio_batch_runs", ["status"]
    )
    op.create_index(
        "idx_ai_studio_batch_runs_exam", "ai_studio_batch_runs", ["exam_id"]
    )
    op.create_index(
        "idx_ai_studio_batch_runs_provider_job",
        "ai_studio_batch_runs",
        ["provider_job_name"],
        unique=True,
    )
