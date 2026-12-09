"""Add AI-answer report origin, reason, institute, dedupe and evidence table.

Revision ID: 20261209_20
Revises: 20261207_19
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "20261209_20"
down_revision: Union[str, Sequence[str], None] = "20261207_19"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("technical_reports") as batch:
        batch.add_column(
            sa.Column("origin", sa.Text(), nullable=False, server_default="GENERAL")
        )
        batch.add_column(sa.Column("subcategory", sa.Text(), nullable=True))
        batch.add_column(sa.Column("institute_id", sa.Text(), nullable=True))
        batch.add_column(sa.Column("dedupe_key", sa.Text(), nullable=True))
        batch.create_foreign_key(
            "fk_technical_reports_institute",
            "institutes",
            ["institute_id"],
            ["id"],
            ondelete="SET NULL",
        )
    op.create_index("idx_tech_rep_origin", "technical_reports", ["origin"])
    op.create_index(
        "ux_tech_rep_dedupe", "technical_reports", ["dedupe_key"], unique=True
    )

    op.create_table(
        "technical_report_contexts",
        sa.Column("report_id", sa.Text(), nullable=False),
        sa.Column("reference_type", sa.Text(), nullable=False),
        sa.Column("chat_session_id", sa.Text(), nullable=True),
        sa.Column("user_message_id", sa.Text(), nullable=True),
        sa.Column("assistant_message_id", sa.Text(), nullable=True),
        sa.Column("turn_index", sa.Integer(), nullable=True),
        sa.Column("snapshot_json", sa.Text(), nullable=False),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.ForeignKeyConstraint(
            ["report_id"], ["technical_reports.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("report_id"),
    )


def downgrade() -> None:
    op.drop_table("technical_report_contexts")
    op.drop_index("ux_tech_rep_dedupe", table_name="technical_reports")
    op.drop_index("idx_tech_rep_origin", table_name="technical_reports")
    with op.batch_alter_table("technical_reports") as batch:
        batch.drop_constraint("fk_technical_reports_institute", type_="foreignkey")
        batch.drop_column("dedupe_key")
        batch.drop_column("institute_id")
        batch.drop_column("subcategory")
        batch.drop_column("origin")
