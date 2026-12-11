"""Add halfvec(768) HNSW cosine index and (institute_id, document_id) btree index on kb_chunks.

Revision ID: 20261211_24
Revises: 20261210_23
"""

from typing import Sequence, Union
from alembic import op

revision: str = "20261211_24"
down_revision: Union[str, Sequence[str], None] = "20261210_23"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute(
            "CREATE INDEX IF NOT EXISTS idx_kb_chunks_emb_hnsw "
            "ON kb_chunks USING hnsw ((embedding::halfvec(768)) halfvec_cosine_ops) "
            "WITH (m = 16, ef_construction = 64)"
        )
        op.execute(
            "CREATE INDEX IF NOT EXISTS idx_kb_chunks_inst_doc "
            "ON kb_chunks (institute_id, document_id)"
        )


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute("DROP INDEX IF EXISTS idx_kb_chunks_inst_doc")
        op.execute("DROP INDEX IF EXISTS idx_kb_chunks_emb_hnsw")
