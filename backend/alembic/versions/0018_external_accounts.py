"""Support provider account IDs that contain letters."""

import sqlalchemy as sa

from alembic import op

revision = "0018_external_accounts"
down_revision = "0017_integrations"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.alter_column(
        "integration_connections",
        "account_id",
        type_=sa.String(),
        postgresql_using="account_id::varchar",
    )


def downgrade() -> None:
    remaining = op.get_bind().scalar(
        sa.text("SELECT count(*) FROM integration_connections WHERE provider <> 'github'")
    )
    if remaining:
        raise RuntimeError("Disconnect Google and Slack accounts before downgrading.")
    op.alter_column(
        "integration_connections",
        "account_id",
        type_=sa.BigInteger(),
        postgresql_using="account_id::bigint",
    )
