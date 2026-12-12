"""Add exam revaluation window override.

Revision ID: 20261212_27
Revises: 20261212_26
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "20261212_27"
down_revision: Union[str, Sequence[str], None] = "20261212_26"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "exams",
        sa.Column("revaluation_window_until", sa.Text(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("exams", "revaluation_window_until")
