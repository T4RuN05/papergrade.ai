"""Add batch_invite_links table and student onboarding provenance columns.

Revision ID: 20261231_33
Revises: 20261231_32
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "20261231_33"
down_revision: Union[str, Sequence[str], None] = "20261231_32"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "batch_invite_links",
        sa.Column("id", sa.Text(), primary_key=True, nullable=False),
        sa.Column("token", sa.Text(), nullable=False),
        sa.Column(
            "institute_id",
            sa.Text(),
            sa.ForeignKey("institutes.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "branch_id",
            sa.Text(),
            sa.ForeignKey("branches.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "batch_id",
            sa.Text(),
            sa.ForeignKey("batches.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "created_by",
            sa.Text(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("label", sa.Text(), nullable=True),
        sa.Column("expires_at", sa.Text(), nullable=False),
        sa.Column("max_uses", sa.Integer(), nullable=True),
        sa.Column("use_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("is_revoked", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("revoked_at", sa.Text(), nullable=True),
        sa.Column(
            "revoked_by",
            sa.Text(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.Column("updated_at", sa.Text(), nullable=False),
    )
    op.create_index("uq_batch_invite_token", "batch_invite_links", ["token"], unique=True)
    op.create_index(
        "idx_batch_invite_active",
        "batch_invite_links",
        ["batch_id", "is_revoked", "expires_at"],
    )
    op.create_index("idx_batch_invite_branch", "batch_invite_links", ["branch_id"])
    op.create_index("idx_batch_invite_inst", "batch_invite_links", ["institute_id"])

    op.add_column(
        "students",
        sa.Column(
            "invite_link_id",
            sa.Text(),
            sa.ForeignKey("batch_invite_links.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    op.add_column(
        "students",
        sa.Column("registration_idempotency_key", sa.Text(), nullable=True),
    )
    op.create_index("idx_students_invite_link", "students", ["invite_link_id"])
    op.create_index(
        "uq_students_reg_idempotency",
        "students",
        ["registration_idempotency_key"],
        unique=True,
    )


def downgrade() -> None:
    op.drop_index("uq_students_reg_idempotency", table_name="students")
    op.drop_index("idx_students_invite_link", table_name="students")
    op.drop_column("students", "registration_idempotency_key")
    op.drop_column("students", "invite_link_id")

    op.drop_index("idx_batch_invite_inst", table_name="batch_invite_links")
    op.drop_index("idx_batch_invite_branch", table_name="batch_invite_links")
    op.drop_index("idx_batch_invite_active", table_name="batch_invite_links")
    op.drop_index("uq_batch_invite_token", table_name="batch_invite_links")
    op.drop_table("batch_invite_links")
