"""Add artifacts_json to chat_messages for server-hydrated Mark artifact cards.

Revision ID: 20261207_19
Revises: 20261206_18
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "20261207_19"
down_revision: Union[str, Sequence[str], None] = "20261206_18"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("chat_messages") as batch:
        batch.add_column(sa.Column("artifacts_json", sa.Text(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("chat_messages") as batch:
        batch.drop_column("artifacts_json")
