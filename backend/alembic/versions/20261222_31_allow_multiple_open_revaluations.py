"""Allow multiple open revaluation requests per submission.

Revision ID: 20261222_31
Revises: 20261219_30
"""

from typing import Sequence, Union

from alembic import op

revision: str = "20261222_31"
down_revision: Union[str, Sequence[str], None] = "20261219_30"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Students may file additional appeals while an earlier request is still
    # pending; each request is tracked and resolved independently.
    op.execute("DROP INDEX IF EXISTS uq_revaluation_open_per_submission")


def downgrade() -> None:
    op.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS uq_revaluation_open_per_submission "
        "ON revaluation_requests (submission_id) "
        "WHERE status IN ('SUBMITTED', 'UNDER_REVIEW')"
    )
