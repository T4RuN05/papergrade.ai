"""Add 3-tier KB visibility (GLOBAL/LIBRARY/INSTITUTE), shared library grants, and upload metadata.

Revision ID: 20261231_35
Revises: 20261231_34
"""

from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa

revision: str = "20261231_35"
down_revision: Union[str, Sequence[str], None] = "20261231_34"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

PRIVATE_HSC_INSTITUTE_IDS = ("inst_e1eeda3473c3", "inst_test_institute")


def upgrade() -> None:
    bind = op.get_bind()
    is_pg = bind.dialect.name == "postgresql"

    with op.batch_alter_table("kb_documents") as batch:
        batch.alter_column("institute_id", existing_type=sa.Text(), nullable=True)
        batch.add_column(sa.Column("visibility", sa.Text(), nullable=False, server_default="INSTITUTE"))
        batch.add_column(sa.Column("status", sa.Text(), nullable=False, server_default="READY"))
        batch.add_column(sa.Column("error_message", sa.Text(), nullable=True))
        batch.add_column(sa.Column("content_hash", sa.Text(), nullable=True))
        batch.add_column(sa.Column("file_name", sa.Text(), nullable=True))
        batch.add_column(sa.Column("file_size_bytes", sa.Integer(), nullable=False, server_default="0"))
        batch.add_column(sa.Column("page_count", sa.Integer(), nullable=True))
        batch.add_column(sa.Column("storage_key", sa.Text(), nullable=True))
        batch.add_column(
            sa.Column(
                "uploaded_by",
                sa.Text(),
                sa.ForeignKey("users.id", ondelete="SET NULL"),
                nullable=True,
            )
        )
        batch.add_column(sa.Column("updated_at", sa.Text(), nullable=True))

    op.create_index(
        "idx_kb_docs_inst_vis_status",
        "kb_documents",
        ["institute_id", "visibility", "status"],
    )
    op.create_index(
        "idx_kb_docs_inst_hash",
        "kb_documents",
        ["institute_id", "content_hash"],
    )

    with op.batch_alter_table("kb_chunks") as batch:
        batch.alter_column("institute_id", existing_type=sa.Text(), nullable=True)

    op.create_table(
        "kb_document_institutes",
        sa.Column(
            "document_id",
            sa.Text(),
            sa.ForeignKey("kb_documents.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "institute_id",
            sa.Text(),
            sa.ForeignKey("institutes.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "granted_by",
            sa.Text(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("created_at", sa.Text(), nullable=False),
    )
    op.create_index(
        "idx_kb_doc_inst_institute",
        "kb_document_institutes",
        ["institute_id", "document_id"],
    )
    op.create_index(
        "idx_kb_chunks_doc_id",
        "kb_chunks",
        ["document_id"],
    )

    # Backfill 1: Only PaperGrade AI POLICY rows remain GLOBAL.
    op.execute(
        "UPDATE kb_documents SET visibility = 'GLOBAL', institute_id = NULL, status = 'READY' "
        "WHERE doc_type = 'POLICY'"
    )
    op.execute(
        "UPDATE kb_chunks SET institute_id = NULL "
        "WHERE document_id IN (SELECT id FROM kb_documents WHERE visibility = 'GLOBAL')"
    )

    # Backfill 2: Existing HSC TEXTBOOK rows become LIBRARY (stored once, never global).
    op.execute(
        "UPDATE kb_documents SET visibility = 'LIBRARY', institute_id = NULL, status = 'READY' "
        "WHERE doc_type = 'TEXTBOOK'"
    )
    op.execute(
        "UPDATE kb_chunks SET institute_id = NULL "
        "WHERE document_id IN (SELECT id FROM kb_documents WHERE visibility = 'LIBRARY')"
    )

    # Backfill 3: Grant existing LIBRARY HSC textbooks privately ONLY to CATCH 25 & TEST INSTITUTE.
    if is_pg:
        op.execute(
            """
            INSERT INTO kb_document_institutes (document_id, institute_id, granted_by, created_at)
            SELECT d.id, i.id, NULL, d.created_at
            FROM kb_documents d
            JOIN institutes i ON i.id IN ('inst_e1eeda3473c3', 'inst_test_institute')
            WHERE d.visibility = 'LIBRARY'
            ON CONFLICT (document_id, institute_id) DO NOTHING
            """
        )
    else:
        op.execute(
            """
            INSERT OR IGNORE INTO kb_document_institutes (document_id, institute_id, granted_by, created_at)
            SELECT d.id, i.id, NULL, d.created_at
            FROM kb_documents d
            JOIN institutes i ON i.id IN ('inst_e1eeda3473c3', 'inst_test_institute')
            WHERE d.visibility = 'LIBRARY'
            """
        )


def downgrade() -> None:
    op.drop_index("idx_kb_chunks_doc_id", table_name="kb_chunks")
    op.drop_index("idx_kb_doc_inst_institute", table_name="kb_document_institutes")
    op.drop_table("kb_document_institutes")

    op.drop_index("idx_kb_docs_inst_hash", table_name="kb_documents")
    op.drop_index("idx_kb_docs_inst_vis_status", table_name="kb_documents")

    with op.batch_alter_table("kb_documents") as batch:
        batch.drop_column("updated_at")
        batch.drop_column("uploaded_by")
        batch.drop_column("storage_key")
        batch.drop_column("page_count")
        batch.drop_column("file_size_bytes")
        batch.drop_column("file_name")
        batch.drop_column("content_hash")
        batch.drop_column("error_message")
        batch.drop_column("status")
        batch.drop_column("visibility")
