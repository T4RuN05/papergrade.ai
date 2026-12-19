"""Add hot functional/composite indexes and partial unique integrity indexes.

Revision ID: 20261219_30
Revises: 20261215_29
"""

from typing import Sequence, Union

from alembic import op

revision: str = "20261219_30"
down_revision: Union[str, Sequence[str], None] = "20261215_29"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Reconcile drifted column present in prod but absent in test/fresh DBs (idempotent)
    op.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS chat_consent_at TEXT")

    # P2-1: Functional & composite indexes for case-insensitive lookups and exam lockout queries
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_users_lower_email ON users (LOWER(email))"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_users_lower_google_email ON users (LOWER(google_email))"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_students_upper_roll_number ON students (UPPER(roll_number))"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_submissions_upper_roll_number ON submissions (UPPER(roll_number))"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_submission_windows_branch_status ON submission_windows (branch_id, status)"
    )

    # P2-2: Partial unique indexes preventing duplicate active submissions and open revaluation requests
    op.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS uq_submissions_active_exam_roll "
        "ON submissions (exam_id, UPPER(roll_number)) "
        "WHERE submission_status = 'SUBMITTED'"
    )
    op.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS uq_revaluation_open_per_submission "
        "ON revaluation_requests (submission_id) "
        "WHERE status IN ('SUBMITTED', 'UNDER_REVIEW')"
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS uq_revaluation_open_per_submission")
    op.execute("DROP INDEX IF EXISTS uq_submissions_active_exam_roll")
    op.execute("DROP INDEX IF EXISTS ix_submission_windows_branch_status")
    op.execute("DROP INDEX IF EXISTS ix_submissions_upper_roll_number")
    op.execute("DROP INDEX IF EXISTS ix_students_upper_roll_number")
    op.execute("DROP INDEX IF EXISTS ix_users_lower_google_email")
    op.execute("DROP INDEX IF EXISTS ix_users_lower_email")
