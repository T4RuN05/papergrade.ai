"""Persist Vertex Batch jobs and their submission mapping."""

from typing import Sequence, Union
from alembic import op


revision: str = "20261129_05"
down_revision: Union[str, Sequence[str], None] = "20261126_04"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE IF NOT EXISTS vertex_batch_runs (
            id TEXT PRIMARY KEY,
            exam_id TEXT NOT NULL REFERENCES exams(id) ON DELETE CASCADE,
            status TEXT NOT NULL DEFAULT 'STAGING',
            provider_job_name TEXT NULL,
            model_name TEXT NOT NULL,
            provider_location TEXT NULL,
            compact_output INTEGER NOT NULL DEFAULT 0,
            input_uri TEXT NULL,
            output_uri TEXT NULL,
            request_keys_json TEXT NOT NULL,
            rubric_json TEXT NOT NULL,
            batch_ids_json TEXT NOT NULL DEFAULT '[]',
            last_error TEXT NULL,
            submitted_at TEXT NULL,
            completed_at TEXT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
    """)
    op.execute(
        "CREATE INDEX IF NOT EXISTS idx_vertex_batch_runs_status "
        "ON vertex_batch_runs (status);"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS idx_vertex_batch_runs_exam "
        "ON vertex_batch_runs (exam_id);"
    )
    op.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS idx_vertex_batch_runs_provider_job "
        "ON vertex_batch_runs (provider_job_name);"
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS idx_vertex_batch_runs_provider_job;")
    op.execute("DROP INDEX IF EXISTS idx_vertex_batch_runs_exam;")
    op.execute("DROP INDEX IF EXISTS idx_vertex_batch_runs_status;")
    op.execute("DROP TABLE IF EXISTS vertex_batch_runs CASCADE;")
