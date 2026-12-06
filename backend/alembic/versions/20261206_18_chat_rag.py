"""Add Multi-Role RAG Assistant schema: kb_documents, kb_chunks, chat_sessions, chat_messages.

Revision ID: 20261206_18
Revises: 20261206_17
"""

from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa

revision: str = "20261206_18"
down_revision: Union[str, Sequence[str], None] = "20261206_17"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    is_pg = bind.dialect.name == "postgresql"

    with op.batch_alter_table("exams") as batch:
        batch.add_column(sa.Column("chat_detail_level", sa.Text(), nullable=False, server_default="CRITERIA"))

    with op.batch_alter_table("users") as batch:
        batch.add_column(sa.Column("chat_consent_at", sa.Text(), nullable=True))

    op.create_table(
        "kb_documents",
        sa.Column("id", sa.Text(), primary_key=True),
        sa.Column("institute_id", sa.Text(), sa.ForeignKey("institutes.id", ondelete="CASCADE"), nullable=False),
        sa.Column("branch_id", sa.Text(), sa.ForeignKey("branches.id", ondelete="SET NULL"), nullable=True),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("doc_type", sa.Text(), nullable=False),  # TEXTBOOK | POLICY | SYLLABUS
        sa.Column("subject", sa.Text(), nullable=True),
        sa.Column("source_key", sa.Text(), nullable=True),
        sa.Column("chunk_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.Text(), nullable=False),
    )

    op.create_table(
        "kb_chunks",
        sa.Column("id", sa.Text(), primary_key=True),
        sa.Column("document_id", sa.Text(), sa.ForeignKey("kb_documents.id", ondelete="CASCADE"), nullable=False),
        sa.Column("institute_id", sa.Text(), sa.ForeignKey("institutes.id", ondelete="CASCADE"), nullable=False),
        sa.Column("chunk_index", sa.Integer(), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("embedding", sa.LargeBinary(), nullable=True),
        sa.Column("created_at", sa.Text(), nullable=False),
    )
    if is_pg:
        op.execute("CREATE EXTENSION IF NOT EXISTS vector")
        op.execute("ALTER TABLE kb_chunks ALTER COLUMN embedding TYPE vector(768) USING NULL")

    op.create_table(
        "chat_sessions",
        sa.Column("id", sa.Text(), primary_key=True),
        sa.Column("user_id", sa.Text(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("institute_id", sa.Text(), nullable=True),
        sa.Column("role", sa.Text(), nullable=False),
        sa.Column("title", sa.Text(), nullable=True),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.Column("updated_at", sa.Text(), nullable=False),
    )
    op.create_index("idx_chat_sessions_user", "chat_sessions", ["user_id", "updated_at"])

    op.create_table(
        "chat_messages",
        sa.Column("id", sa.Text(), primary_key=True),
        sa.Column("session_id", sa.Text(), sa.ForeignKey("chat_sessions.id", ondelete="CASCADE"), nullable=False),
        sa.Column("user_id", sa.Text(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("sender", sa.Text(), nullable=False),  # USER | ASSISTANT
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("created_at", sa.Text(), nullable=False),
    )
    op.create_index("idx_chat_messages_session", "chat_messages", ["session_id", "created_at"])


def downgrade() -> None:
    op.drop_index("idx_chat_messages_session", table_name="chat_messages")
    op.drop_table("chat_messages")
    op.drop_index("idx_chat_sessions_user", table_name="chat_sessions")
    op.drop_table("chat_sessions")
    op.drop_table("kb_chunks")
    op.drop_table("kb_documents")
    with op.batch_alter_table("users") as batch:
        batch.drop_column("chat_consent_at")
    with op.batch_alter_table("exams") as batch:
        batch.drop_column("chat_detail_level")
