"""Add multi-tenant kb_figures table and kb_documents.figure_count column.

Revision ID: 20261231_37
Revises: 20261231_36
"""

from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa

revision: str = "20261231_37"
down_revision: Union[str, Sequence[str], None] = "20261231_36"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "kb_figures",
        sa.Column("id", sa.Text(), primary_key=True),
        sa.Column(
            "document_id",
            sa.Text(),
            sa.ForeignKey("kb_documents.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "institute_id",
            sa.Text(),
            sa.ForeignKey("institutes.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column("pdf_page", sa.Integer(), nullable=False),
        sa.Column("printed_page", sa.Integer(), nullable=True),
        sa.Column("chapter_title", sa.Text(), nullable=True),
        sa.Column("fig_label", sa.Text(), nullable=False),
        sa.Column("fig_num", sa.Text(), nullable=False),
        sa.Column("caption", sa.Text(), nullable=True),
        sa.Column("semantic_caption", sa.Text(), nullable=True),
        sa.Column("keywords_json", sa.Text(), nullable=True),
        sa.Column("r2_key", sa.Text(), nullable=False),
        sa.Column("width", sa.Integer(), nullable=True),
        sa.Column("height", sa.Integer(), nullable=True),
        sa.Column("is_valid_diagram", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("created_at", sa.Text(), nullable=False),
    )

    op.create_index("idx_kb_figures_doc_page", "kb_figures", ["document_id", "pdf_page"])
    op.create_index("idx_kb_figures_doc_fignum", "kb_figures", ["document_id", "fig_num"])
    op.create_index("idx_kb_figures_inst", "kb_figures", ["institute_id"])

    with op.batch_alter_table("kb_documents") as batch:
        batch.add_column(
            sa.Column(
                "figure_count",
                sa.Integer(),
                nullable=False,
                server_default="0",
            )
        )


def downgrade() -> None:
    with op.batch_alter_table("kb_documents") as batch:
        batch.drop_column("figure_count")

    op.drop_index("idx_kb_figures_inst", table_name="kb_figures")
    op.drop_index("idx_kb_figures_doc_fignum", table_name="kb_figures")
    op.drop_index("idx_kb_figures_doc_page", table_name="kb_figures")
    op.drop_table("kb_figures")
