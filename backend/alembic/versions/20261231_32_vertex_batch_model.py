"""Add per-exam and per-queue Vertex Batch model selection.

Revision ID: 20261231_32
Revises: 20261222_31
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "20261231_32"
down_revision: Union[str, Sequence[str], None] = "20261222_31"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("exams", sa.Column("vertex_batch_model", sa.Text(), nullable=True))
    op.add_column(
        "evaluation_queue",
        sa.Column("vertex_batch_model", sa.Text(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("evaluation_queue", "vertex_batch_model")
    op.drop_column("exams", "vertex_batch_model")
