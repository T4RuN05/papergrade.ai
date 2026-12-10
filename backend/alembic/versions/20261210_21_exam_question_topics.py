"""Add exam_question_topics table for curriculum topic tagging.

Revision ID: 20261210_21
Revises: 20261209_20
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "20261210_21"
down_revision: Union[str, Sequence[str], None] = "20261209_20"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "exam_question_topics",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("exam_id", sa.Text(), nullable=False),
        sa.Column("question_id", sa.Text(), nullable=False),
        sa.Column("subject", sa.Text(), nullable=False, server_default=""),
        sa.Column("book_title", sa.Text(), nullable=True),
        sa.Column("chapter_name", sa.Text(), nullable=False),
        sa.Column("subtopic", sa.Text(), nullable=False, server_default=""),
        sa.Column("textbook_pages", sa.Text(), nullable=True),
        sa.Column("confidence", sa.Float(), nullable=False, server_default="0"),
        sa.Column("source", sa.Text(), nullable=False, server_default="AI_VECTOR"),
        sa.Column("updated_at", sa.Text(), nullable=False),
        sa.ForeignKeyConstraint(["exam_id"], ["exams.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("exam_id", "question_id", name="uq_exam_question_topic"),
    )
    op.create_index("idx_eqt_exam_chapter", "exam_question_topics", ["exam_id", "chapter_name"])
    op.create_index("idx_eqt_subject_chapter", "exam_question_topics", ["subject", "chapter_name"])


def downgrade() -> None:
    op.drop_index("idx_eqt_subject_chapter", table_name="exam_question_topics")
    op.drop_index("idx_eqt_exam_chapter", table_name="exam_question_topics")
    op.drop_table("exam_question_topics")
