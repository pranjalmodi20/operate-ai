"""Join the connector account and RAG index revisions."""

revision = "0019_merge_account_and_rag"
down_revision = ("0018_external_accounts", "0018_rag_source_index")
branch_labels = None
depends_on = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
