"""Persist per-exam evaluation mode."""

from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa


revision: str = "20261129_06"
down_revision: Union[str, Sequence[str], None] = "20261129_05"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "exams",
        sa.Column(
            "evaluation_mode",
            sa.Text(),
            nullable=False,
            server_default=sa.text("'REALTIME'"),
        ),
    )


def downgrade() -> None:
    op.drop_column("exams", "evaluation_mode")
