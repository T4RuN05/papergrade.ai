"""Add email_logs audit table for transactional email tracking.

Revision ID: 20261205_13
Revises: 20261204_12
"""

from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa

revision: str = "20261205_13"
down_revision: Union[str, Sequence[str], None] = "20261204_12"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "email_logs",
        sa.Column("id", sa.Text, primary_key=True),
        sa.Column("direction", sa.Text, nullable=False),
        sa.Column("email_type", sa.Text, nullable=False),
        sa.Column("to_email", sa.Text, nullable=False),
        sa.Column("to_name", sa.Text, nullable=True),
        sa.Column("from_email", sa.Text, nullable=True),
        sa.Column("subject", sa.Text, nullable=False),
        sa.Column("status", sa.Text, nullable=False),
        sa.Column("brevo_status_code", sa.Integer, nullable=True),
        sa.Column("error_detail", sa.Text, nullable=True),
        sa.Column("related_user_id", sa.Text, nullable=True),
        sa.Column("related_resource_type", sa.Text, nullable=True),
        sa.Column("related_resource_id", sa.Text, nullable=True),
        sa.Column("institute_name", sa.Text, nullable=True),
        sa.Column("branch_name", sa.Text, nullable=True),
        sa.Column("created_at", sa.Text, nullable=False),
    )
    op.create_index("idx_email_log_direction", "email_logs", ["direction"])
    op.create_index("idx_email_log_type", "email_logs", ["email_type"])
    op.create_index("idx_email_log_status", "email_logs", ["status"])
    op.create_index("idx_email_log_created", "email_logs", ["created_at"])
    op.create_index("idx_email_log_to_email", "email_logs", ["to_email"])


def downgrade() -> None:
    op.drop_index("idx_email_log_to_email", table_name="email_logs")
    op.drop_index("idx_email_log_created", table_name="email_logs")
    op.drop_index("idx_email_log_status", table_name="email_logs")
    op.drop_index("idx_email_log_type", table_name="email_logs")
    op.drop_index("idx_email_log_direction", table_name="email_logs")
    op.drop_table("email_logs")
