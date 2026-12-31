"""Add Student Resources flags, batch scoping, per-institute library visibility, and chat sources persistence.

Revision ID: 20261231_36
Revises: 20261231_35
"""

from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa

revision: str = "20261231_36"
down_revision: Union[str, Sequence[str], None] = "20261231_35"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("kb_documents") as batch:
        batch.add_column(
            sa.Column(
                "is_student_visible",
                sa.Integer(),
                nullable=False,
                server_default="0",
            )
        )
        batch.add_column(
            sa.Column(
                "enable_embeddings",
                sa.Integer(),
                nullable=False,
                server_default="1",
            )
        )
        batch.add_column(
            sa.Column(
                "allow_download",
                sa.Integer(),
                nullable=False,
                server_default="1",
            )
        )
        batch.add_column(sa.Column("description", sa.Text(), nullable=True))
        batch.add_column(
            sa.Column(
                "batch_id",
                sa.Text(),
                sa.ForeignKey("batches.id", ondelete="SET NULL"),
                nullable=True,
            )
        )

    op.create_index(
        "idx_kb_docs_student_vis",
        "kb_documents",
        ["institute_id", "is_student_visible", "status"],
    )

    with op.batch_alter_table("kb_document_institutes") as batch:
        batch.add_column(
            sa.Column(
                "is_student_visible",
                sa.Integer(),
                nullable=False,
                server_default="0",
            )
        )

    with op.batch_alter_table("chat_messages") as batch:
        batch.add_column(sa.Column("sources_json", sa.Text(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("chat_messages") as batch:
        batch.drop_column("sources_json")

    with op.batch_alter_table("kb_document_institutes") as batch:
        batch.drop_column("is_student_visible")

    op.drop_index("idx_kb_docs_student_vis", table_name="kb_documents")

    with op.batch_alter_table("kb_documents") as batch:
        batch.drop_column("batch_id")
        batch.drop_column("description")
        batch.drop_column("allow_download")
        batch.drop_column("enable_embeddings")
        batch.drop_column("is_student_visible")
