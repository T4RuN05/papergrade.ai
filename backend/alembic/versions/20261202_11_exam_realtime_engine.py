"""Persist the per-exam realtime grading engine.

Exams can grade realtime with either the multi-key Gemini free pool or a single
Vercel AI Gateway (Qwen) key. Existing rows keep the previous behaviour, so the
column defaults to GEMINI_POOL.
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = "20261202_11"
down_revision: Union[str, Sequence[str], None] = "20261130_10"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "exams",
        sa.Column(
            "realtime_engine",
            sa.Text(),
            nullable=False,
            server_default=sa.text("'GEMINI_POOL'"),
        ),
    )


def downgrade() -> None:
    op.drop_column("exams", "realtime_engine")
