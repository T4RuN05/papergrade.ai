"""Add topic_snapshot_json column to exam_analytics_snapshots.

Revision ID: 20261212_25
Revises: 20261211_24
"""

from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect

revision: str = "20261212_25"
down_revision: Union[str, Sequence[str], None] = "20261211_24"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    cols = {c["name"] for c in inspect(bind).get_columns("exam_analytics_snapshots")}
    if "topic_snapshot_json" not in cols:
        op.add_column(
            "exam_analytics_snapshots",
            sa.Column("topic_snapshot_json", sa.Text(), nullable=True),
        )


def downgrade() -> None:
    bind = op.get_bind()
    cols = {c["name"] for c in inspect(bind).get_columns("exam_analytics_snapshots")}
    if "topic_snapshot_json" in cols:
        op.drop_column("exam_analytics_snapshots", "topic_snapshot_json")
