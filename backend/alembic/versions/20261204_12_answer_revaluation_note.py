"""Separate re-evaluation guidance notes from the general grading rationale.

Secondary re-evaluation used to fold "how the teacher's request was applied" into
`grading_rationale`. That column is now the general explanation only; the note
about the guidance request lives in `answers.revaluation_note`. Existing rows keep
an empty note and their current rationale.
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "20261204_12"
down_revision: Union[str, Sequence[str], None] = "20261202_11"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "answers",
        sa.Column("revaluation_note", sa.Text(), nullable=False, server_default=""),
    )


def downgrade() -> None:
    op.drop_column("answers", "revaluation_note")
