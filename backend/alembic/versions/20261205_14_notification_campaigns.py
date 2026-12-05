"""Add notification campaigns and per-recipient delivery ledger.

Revision ID: 20261205_14
Revises: 20261205_13
"""

from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa

revision: str = "20261205_14"
down_revision: Union[str, Sequence[str], None] = "20261205_13"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "notification_campaigns",
        sa.Column("id", sa.Text, primary_key=True),
        sa.Column("institute_id", sa.Text, nullable=True),
        sa.Column("branch_id", sa.Text, nullable=True),
        sa.Column("name", sa.Text, nullable=False),
        sa.Column("category", sa.Text, nullable=False),
        sa.Column("tier", sa.Text, nullable=False, server_default="BROADCAST"),
        sa.Column("channels_json", sa.Text, nullable=False, server_default='["inapp", "push"]'),
        sa.Column("title", sa.Text, nullable=False, server_default=""),
        sa.Column("body", sa.Text, nullable=False, server_default=""),
        sa.Column("image_url", sa.Text, nullable=True),
        sa.Column("link_url", sa.Text, nullable=True),
        sa.Column("audience_json", sa.Text, nullable=False, server_default="{}"),
        sa.Column("audience_count", sa.Integer, nullable=True),
        sa.Column("status", sa.Text, nullable=False, server_default="DRAFT"),
        sa.Column("schedule_at", sa.Text, nullable=True),
        sa.Column("timezone", sa.Text, nullable=False, server_default="Asia/Kolkata"),
        sa.Column("idempotency_key", sa.Text, nullable=True, unique=True),
        sa.Column("created_by", sa.Text, nullable=True),
        sa.Column("approved_by", sa.Text, nullable=True),
        sa.Column("approved_at", sa.Text, nullable=True),
        sa.Column("started_at", sa.Text, nullable=True),
        sa.Column("completed_at", sa.Text, nullable=True),
        sa.Column("locked_by", sa.Text, nullable=True),
        sa.Column("locked_until", sa.Text, nullable=True),
        sa.Column("sent_count", sa.Integer, nullable=False, server_default="0"),
        sa.Column("skipped_count", sa.Integer, nullable=False, server_default="0"),
        sa.Column("failed_count", sa.Integer, nullable=False, server_default="0"),
        sa.Column("created_at", sa.Text, nullable=False),
        sa.Column("updated_at", sa.Text, nullable=False),
    )
    op.create_index("idx_campaign_status_schedule", "notification_campaigns", ["status", "schedule_at"])
    op.create_index("idx_campaign_institute", "notification_campaigns", ["institute_id"])
    op.create_index("idx_campaign_created", "notification_campaigns", [sa.text("created_at DESC")])

    op.create_table(
        "campaign_recipients",
        sa.Column("id", sa.Text, primary_key=True),
        sa.Column(
            "campaign_id",
            sa.Text,
            sa.ForeignKey("notification_campaigns.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("user_id", sa.Text, nullable=False),
        sa.Column("status", sa.Text, nullable=False, server_default="PENDING"),
        sa.Column("skip_reason", sa.Text, nullable=True),
        sa.Column("push_status", sa.Text, nullable=True),
        sa.Column("notification_id", sa.Text, nullable=True),
        sa.Column("attempts", sa.Integer, nullable=False, server_default="0"),
        sa.Column("last_error", sa.Text, nullable=True),
        sa.Column("sent_at", sa.Text, nullable=True),
        sa.Column("created_at", sa.Text, nullable=False),
        sa.UniqueConstraint("campaign_id", "user_id", name="uq_campaign_recipient"),
    )
    op.create_index(
        "idx_recipient_campaign_status", "campaign_recipients", ["campaign_id", "status"]
    )
    op.create_index("idx_recipient_user_sent", "campaign_recipients", ["user_id", "sent_at"])

    op.add_column("notifications", sa.Column("campaign_id", sa.Text, nullable=True))
    op.add_column("notifications", sa.Column("category", sa.Text, nullable=True))
    op.create_index("idx_notif_campaign", "notifications", ["campaign_id"])


def downgrade() -> None:
    op.drop_index("idx_notif_campaign", table_name="notifications")
    op.drop_column("notifications", "category")
    op.drop_column("notifications", "campaign_id")

    op.drop_index("idx_recipient_user_sent", table_name="campaign_recipients")
    op.drop_index("idx_recipient_campaign_status", table_name="campaign_recipients")
    op.drop_table("campaign_recipients")

    op.drop_index("idx_campaign_created", table_name="notification_campaigns")
    op.drop_index("idx_campaign_institute", table_name="notification_campaigns")
    op.drop_index("idx_campaign_status_schedule", table_name="notification_campaigns")
    op.drop_table("notification_campaigns")
