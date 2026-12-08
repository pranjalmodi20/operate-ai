"""Index source replacement and cascade deletion in the RAG index."""

from collections.abc import Sequence

from alembic import op

revision: str = "0018_rag_source_index"
down_revision: str | Sequence[str] | None = "0017_integrations"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_index(
        "ix_rag_chunks_source", "rag_chunks", ["organization_id", "source_type", "source_id"]
    )


def downgrade() -> None:
    op.drop_index("ix_rag_chunks_source", table_name="rag_chunks")
