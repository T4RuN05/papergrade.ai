"""Add anti-cheat capture_source, page_hashes_json, and integrity_flags_json to submissions.

Revision ID: 20261210_23
Revises: 20261210_22
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "20261210_23"
down_revision: Union[str, Sequence[str], None] = "20261210_22"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("submissions") as batch:
        batch.add_column(sa.Column("capture_source", sa.Text(), nullable=True))
        batch.add_column(sa.Column("page_hashes_json", sa.Text(), nullable=True))
        batch.add_column(sa.Column("integrity_flags_json", sa.Text(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("submissions") as batch:
        batch.drop_column("integrity_flags_json")
        batch.drop_column("page_hashes_json")
        batch.drop_column("capture_source")
