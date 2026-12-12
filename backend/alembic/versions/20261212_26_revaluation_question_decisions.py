"""Add per-question revaluation decisions.

Revision ID: 20261212_26
Revises: 20261212_25
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "20261212_26"
down_revision: Union[str, Sequence[str], None] = "20261212_25"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "revaluation_question_decisions",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("request_id", sa.Text(), nullable=False),
        sa.Column("question_id", sa.Text(), nullable=False),
        sa.Column("decision", sa.Text(), nullable=False),
        sa.Column("revised_marks", sa.REAL(), nullable=True),
        sa.Column("reviewer_notes", sa.Text(), nullable=False, server_default=""),
        sa.Column("delta_marks", sa.REAL(), nullable=True),
        sa.Column("resolved_by", sa.Text(), nullable=True),
        sa.Column("resolved_at", sa.Text(), nullable=False),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.ForeignKeyConstraint(
            ["request_id"], ["revaluation_requests.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "idx_reval_qdecision_req",
        "revaluation_question_decisions",
        ["request_id"],
    )
    op.create_index(
        "ux_reval_qdecision_request_question",
        "revaluation_question_decisions",
        ["request_id", "question_id"],
        unique=True,
    )


def downgrade() -> None:
    op.drop_index(
        "ux_reval_qdecision_request_question",
        table_name="revaluation_question_decisions",
    )
    op.drop_index(
        "idx_reval_qdecision_req", table_name="revaluation_question_decisions"
    )
    op.drop_table("revaluation_question_decisions")
