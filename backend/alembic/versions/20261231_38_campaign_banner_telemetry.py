"""Add campaign banner dismiss_policy/action_type and recipient telemetry columns.

Revision ID: 20261231_38
Revises: 20261231_37
"""

from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa

revision: str = "20261231_38"
down_revision: Union[str, Sequence[str], None] = "20261231_37"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("notification_campaigns") as batch:
        batch.add_column(
            sa.Column(
                "dismiss_policy",
                sa.Text(),
                nullable=False,
                server_default="PERMANENT",
            )
        )
        batch.add_column(
            sa.Column(
                "action_type",
                sa.Text(),
                nullable=False,
                server_default="LINK",
            )
        )

    with op.batch_alter_table("campaign_recipients") as batch:
        batch.add_column(sa.Column("banner_seen_at", sa.Text(), nullable=True))
        batch.add_column(sa.Column("banner_clicked_at", sa.Text(), nullable=True))
        batch.add_column(sa.Column("banner_completed_at", sa.Text(), nullable=True))
        batch.add_column(sa.Column("last_dismissed_at", sa.Text(), nullable=True))
        batch.add_column(
            sa.Column(
                "dismiss_count",
                sa.Integer(),
                nullable=False,
                server_default="0",
            )
        )


def downgrade() -> None:
    with op.batch_alter_table("campaign_recipients") as batch:
        batch.drop_column("dismiss_count")
        batch.drop_column("last_dismissed_at")
        batch.drop_column("banner_completed_at")
        batch.drop_column("banner_clicked_at")
        batch.drop_column("banner_seen_at")

    with op.batch_alter_table("notification_campaigns") as batch:
        batch.drop_column("action_type")
        batch.drop_column("dismiss_policy")
