"""Add campaign banner surface fields.

Revision ID: 20261212_28
Revises: 20261212_27
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "20261212_28"
down_revision: Union[str, Sequence[str], None] = "20261212_27"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "notification_campaigns",
        sa.Column("surface", sa.Text(), nullable=False, server_default="STANDARD"),
    )
    op.add_column(
        "notification_campaigns",
        sa.Column("banner_priority", sa.Integer(), nullable=False, server_default="40"),
    )
    op.add_column(
        "notification_campaigns",
        sa.Column("banner_ends_at", sa.Text(), nullable=True),
    )
    op.add_column(
        "campaign_recipients",
        sa.Column("banner_dismissed_at", sa.Text(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("campaign_recipients", "banner_dismissed_at")
    op.drop_column("notification_campaigns", "banner_ends_at")
    op.drop_column("notification_campaigns", "banner_priority")
    op.drop_column("notification_campaigns", "surface")
