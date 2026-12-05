"""Add campaign_media gallery table for reusable R2 banner images.

Revision ID: 20261205_15
Revises: 20261205_14
"""

from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa

revision: str = "20261205_15"
down_revision: Union[str, Sequence[str], None] = "20261205_14"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "campaign_media",
        sa.Column("id", sa.Text, primary_key=True),
        sa.Column("storage_key", sa.Text, nullable=False),
        sa.Column("filename", sa.Text, nullable=False),
        sa.Column("content_type", sa.Text, nullable=False),
        sa.Column("size_bytes", sa.Integer, nullable=False, server_default="0"),
        sa.Column("width", sa.Integer, nullable=True),
        sa.Column("height", sa.Integer, nullable=True),
        sa.Column("uploaded_by", sa.Text, nullable=True),
        sa.Column("created_at", sa.Text, nullable=False),
    )
    op.create_index("idx_campaign_media_created", "campaign_media", [sa.text("created_at DESC")])


def downgrade() -> None:
    op.drop_index("idx_campaign_media_created", table_name="campaign_media")
    op.drop_table("campaign_media")
