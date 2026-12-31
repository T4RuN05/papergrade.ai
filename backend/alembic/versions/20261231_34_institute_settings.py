"""Add institute_settings table for per-institute configuration overrides.

Revision ID: 20261231_34
Revises: 20261231_33
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "20261231_34"
down_revision: Union[str, Sequence[str], None] = "20261231_33"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "institute_settings",
        sa.Column(
            "institute_id",
            sa.Text(),
            sa.ForeignKey("institutes.id", ondelete="CASCADE"),
            primary_key=True,
            nullable=False,
        ),
        sa.Column("config_json", sa.Text(), nullable=False, server_default="{}"),
        sa.Column(
            "updated_by",
            sa.Text(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.Column("updated_at", sa.Text(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("institute_settings")
