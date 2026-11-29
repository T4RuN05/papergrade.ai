"""Persist idempotent per-request Vertex Batch usage telemetry."""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "20261129_07"
down_revision: Union[str, Sequence[str], None] = "20261129_06"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "api_usage_events",
        sa.Column("provider_job_name", sa.Text(), nullable=True),
    )
    op.add_column(
        "api_usage_events",
        sa.Column("provider_request_key", sa.Text(), nullable=True),
    )
    op.add_column(
        "api_usage_events",
        sa.Column("provider_location", sa.Text(), nullable=True),
    )
    op.create_index(
        "uq_api_usage_provider_request",
        "api_usage_events",
        ["provider_job_name", "provider_request_key"],
        unique=True,
    )
    op.add_column(
        "vertex_batch_runs",
        sa.Column("provider_location", sa.Text(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("vertex_batch_runs", "provider_location")
    op.drop_index("uq_api_usage_provider_request", table_name="api_usage_events")
    op.drop_column("api_usage_events", "provider_location")
    op.drop_column("api_usage_events", "provider_request_key")
    op.drop_column("api_usage_events", "provider_job_name")
