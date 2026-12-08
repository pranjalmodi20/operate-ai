"""add external workspace integrations"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0017_integrations"
down_revision: str | Sequence[str] | None = "0016_predictions"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


ORG = "NULLIF(current_setting('operate.organization_id', true), '')::uuid"
ACTOR = "NULLIF(current_setting('operate.actor_id', true), '')::uuid"


def policies():
    for table in (
        "integration_connections",
        "integration_oauth_attempts",
        "integration_sources",
        "integration_items",
        "integration_webhook_receipts",
    ):
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
    owner = f"organization_id = {ORG} AND user_id = {ACTOR}"
    project = (
        f"public.monitor_notice_visible(organization_id, project_id, 'project_members', {ACTOR})"
    )
    op.execute(
        f"CREATE POLICY integration_self ON integration_connections USING ({owner}) "
        f"WITH CHECK ({owner})"
    )
    op.execute(
        f"CREATE POLICY integration_oauth_read ON integration_oauth_attempts FOR SELECT "
        f"USING (user_id = {ACTOR})"
    )
    op.execute(
        "CREATE POLICY integration_oauth_create ON integration_oauth_attempts FOR INSERT "
        f"WITH CHECK ({owner})"
    )
    op.execute(
        "CREATE POLICY integration_oauth_consume ON integration_oauth_attempts FOR DELETE "
        f"USING (user_id = {ACTOR})"
    )
    op.execute(
        f"CREATE POLICY integration_source_owner ON integration_sources "
        f"USING ({owner} AND {project}) "
        f"WITH CHECK ({owner} AND {project})"
    )
    permitted = (
        f"{owner} AND EXISTS (SELECT 1 FROM public.integration_sources s "
        "WHERE s.id = integration_items.source_id "
        "AND s.organization_id = integration_items.organization_id "
        "AND s.user_id = integration_items.user_id)"
    )
    op.execute(
        f"CREATE POLICY integration_item_owner ON integration_items USING ({permitted}) "
        f"WITH CHECK ({permitted})"
    )


def functions():
    op.execute("""
        CREATE FUNCTION public.queue_github_delivery(
            delivery uuid, installation bigint, repository bigint
        )
        RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog AS $$
        BEGIN
            DELETE FROM public.integration_webhook_receipts
              WHERE received_at < statement_timestamp() - interval '7 days';
            INSERT INTO public.integration_webhook_receipts (id) VALUES (delivery)
              ON CONFLICT DO NOTHING;
            IF NOT FOUND THEN RETURN; END IF;
            UPDATE public.integration_sources
              SET next_at = least(next_at, statement_timestamp())
              WHERE installation_id = installation
                AND (repository IS NULL OR external_id = repository)
                AND status NOT IN ('rate_limited', 'provider_unavailable');
        END
        $$;
        CREATE FUNCTION public.integration_due_sources()
        RETURNS TABLE (id uuid, organization_id uuid, user_id uuid, project_id uuid)
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog AS $$
          SELECT s.id, s.organization_id, s.user_id, s.project_id FROM public.integration_sources s
          WHERE s.next_at <= statement_timestamp() ORDER BY s.next_at, s.id LIMIT 10
        $$;
        CREATE FUNCTION public.defer_integration_source(source uuid)
        RETURNS void LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog AS $$
          UPDATE public.integration_sources SET next_at = statement_timestamp() + interval '1 hour'
          WHERE id = source AND next_at <= statement_timestamp()
        $$;
        REVOKE EXECUTE ON FUNCTION public.queue_github_delivery(uuid, bigint, bigint) FROM PUBLIC;
        REVOKE EXECUTE ON FUNCTION public.integration_due_sources() FROM PUBLIC;
        REVOKE EXECUTE ON FUNCTION public.defer_integration_source(uuid) FROM PUBLIC;
    """)


def upgrade() -> None:
    op.create_table(
        "integration_webhook_receipts",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "received_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_integration_webhook_receipts_received_at"),
        "integration_webhook_receipts",
        ["received_at"],
        unique=False,
    )
    op.create_table(
        "integration_connections",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("provider", sa.String(), nullable=False),
        sa.Column("account_id", sa.BigInteger(), nullable=False),
        sa.Column("account_label", sa.String(), nullable=False),
        sa.Column("credentials", sa.LargeBinary(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("scopes", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column(
            "connected_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("organization_id", "user_id", "id"),
        sa.UniqueConstraint("organization_id", "user_id", "provider"),
    )
    op.create_table(
        "integration_oauth_attempts",
        sa.Column("state_hash", sa.String(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("provider", sa.String(), nullable=False),
        sa.Column("verifier", sa.LargeBinary(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("state_hash"),
    )
    op.create_index(
        op.f("ix_integration_oauth_attempts_expires_at"),
        "integration_oauth_attempts",
        ["expires_at"],
        unique=False,
    )
    op.create_table(
        "integration_sources",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("connection_id", sa.Uuid(), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("installation_id", sa.BigInteger(), nullable=False),
        sa.Column("external_id", sa.BigInteger(), nullable=False),
        sa.Column("label", sa.String(), nullable=False),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("etag", sa.String(), nullable=True),
        sa.Column("attempts", sa.Integer(), server_default="0", nullable=False),
        sa.Column(
            "next_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.Column("synced_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["organization_id", "project_id"],
            ["projects.organization_id", "projects.id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "user_id", "connection_id"],
            [
                "integration_connections.organization_id",
                "integration_connections.user_id",
                "integration_connections.id",
            ],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("connection_id", "project_id", "external_id"),
        sa.UniqueConstraint("organization_id", "user_id", "id"),
    )
    op.create_index(
        "ix_integration_sources_due", "integration_sources", ["next_at", "id"], unique=False
    )
    op.create_index(
        "ix_integration_sources_provider_resource",
        "integration_sources",
        ["installation_id", "external_id"],
        unique=False,
    )
    op.create_table(
        "integration_items",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("source_id", sa.Uuid(), nullable=False),
        sa.Column("external_id", sa.BigInteger(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("payload", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.ForeignKeyConstraint(
            ["organization_id", "user_id", "source_id"],
            [
                "integration_sources.organization_id",
                "integration_sources.user_id",
                "integration_sources.id",
            ],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("organization_id", "user_id", "source_id", "external_id"),
    )

    policies()
    functions()


def downgrade() -> None:
    op.execute("DROP FUNCTION public.defer_integration_source(uuid)")
    op.execute("DROP FUNCTION public.integration_due_sources()")
    op.execute("DROP FUNCTION public.queue_github_delivery(uuid, bigint, bigint)")
    op.drop_table("integration_items")
    op.drop_index("ix_integration_sources_provider_resource", table_name="integration_sources")
    op.drop_index("ix_integration_sources_due", table_name="integration_sources")
    op.drop_table("integration_sources")
    op.drop_index(
        op.f("ix_integration_oauth_attempts_expires_at"), table_name="integration_oauth_attempts"
    )
    op.drop_table("integration_oauth_attempts")
    op.drop_table("integration_connections")
    op.drop_index(
        op.f("ix_integration_webhook_receipts_received_at"),
        table_name="integration_webhook_receipts",
    )
    op.drop_table("integration_webhook_receipts")
