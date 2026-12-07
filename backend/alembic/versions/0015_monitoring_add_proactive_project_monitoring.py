"""add proactive project monitoring"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0015_monitoring"
down_revision: str | Sequence[str] | None = "0014_agents"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


WORKER = "current_user = 'operate_intelligence_worker'"
ORG = "NULLIF(current_setting('operate.organization_id', true), '')::uuid"
PROJECT = "NULLIF(current_setting('operate.project_id', true), '')::uuid"
ACTOR = "NULLIF(current_setting('operate.actor_id', true), '')::uuid"
SCOPED_WORKER = f"({WORKER}) AND organization_id = {ORG} AND project_id = {PROJECT}"
VISIBLE = (
    f"organization_id = {ORG} AND NOT ({WORKER}) AND "
    f"public.monitor_notice_visible(organization_id, project_id, 'project_members', {ACTOR})"
)
OWNER = (
    f"({VISIBLE}) AND project_id = {PROJECT} AND "
    "current_setting('operate.project_access', true) = 'owner'"
)


def install_policies():
    op.execute("""
        CREATE FUNCTION public.monitor_notice_visible(
            tenant uuid, project uuid, audience text, actor uuid
        )
        RETURNS boolean LANGUAGE sql STABLE SET search_path = pg_catalog, public AS $$
          SELECT audience IN ('project_members', 'project_managers', 'operators') AND EXISTS (
            SELECT 1 FROM public.organization_memberships m
            JOIN public.projects p ON p.organization_id = tenant AND p.id = project
            WHERE m.organization_id = tenant AND m.user_id = actor AND (
              m.role = 'owner'
              OR (p.owner_membership_id = m.id AND (
                audience IN ('operators', 'project_members') OR m.role = 'manager'
              ))
              OR EXISTS (
                SELECT 1 FROM public.project_members pm
                WHERE pm.organization_id = tenant AND pm.project_id = project
                  AND pm.membership_id = m.id AND (
                    audience = 'project_members' OR (m.role = 'manager' AND pm.role = 'editor')
                  )
              )
            )
          )
        $$;
    """)
    for table in (
        "monitor_jobs",
        "monitor_preferences",
        "monitor_insights",
        "monitor_snapshots",
        "monitor_reports",
        "monitor_usage",
        "monitor_notices",
        "monitor_receipts",
    ):
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        if table not in ("monitor_jobs", "monitor_preferences"):
            op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")

    operator = (
        f"organization_id = {ORG} AND public.monitor_notice_visible("
        f"organization_id, project_id, 'operators', {ACTOR})"
    )
    for table in ("monitor_snapshots", "monitor_insights", "monitor_reports", "monitor_usage"):
        reader = operator if table == "monitor_usage" else VISIBLE
        op.execute(
            f"CREATE POLICY monitor_read ON {table} FOR SELECT "
            f"USING (({reader}) OR ({SCOPED_WORKER}))"
        )
        writer = f"({SCOPED_WORKER}) OR ({OWNER})" if table == "monitor_insights" else SCOPED_WORKER
        op.execute(
            f"CREATE POLICY monitor_insert ON {table} FOR INSERT WITH CHECK ({SCOPED_WORKER})"
        )
        if table != "monitor_snapshots":
            op.execute(
                f"CREATE POLICY monitor_update ON {table} FOR UPDATE "
                f"USING ({writer}) WITH CHECK ({writer})"
            )

    for table, reader, writer in (
        ("monitor_preferences", f"({VISIBLE}) OR ({WORKER})", f"({OWNER}) OR ({WORKER})"),
        ("monitor_jobs", f"({operator}) OR ({WORKER})", WORKER),
    ):
        op.execute(f"CREATE POLICY monitor_read ON {table} FOR SELECT USING ({reader})")
        op.execute(f"CREATE POLICY monitor_insert ON {table} FOR INSERT WITH CHECK ({writer})")
        op.execute(
            f"CREATE POLICY monitor_update ON {table} FOR UPDATE "
            f"USING ({writer}) WITH CHECK ({writer})"
        )

    notice = (
        f"organization_id = {ORG} AND public.monitor_notice_visible("
        f"organization_id, project_id, audience, {ACTOR})"
    )
    op.execute(
        "CREATE POLICY monitor_notice_read ON monitor_notices FOR SELECT "
        f"USING (({notice}) OR ({SCOPED_WORKER}))"
    )
    op.execute(
        "CREATE POLICY monitor_notice_write ON monitor_notices FOR INSERT "
        f"WITH CHECK ({SCOPED_WORKER})"
    )
    receipt = (
        f"user_id = {ACTOR} AND EXISTS ("
        "SELECT 1 FROM public.monitor_notices n WHERE n.id = notice_id)"
    )
    op.execute(
        f"CREATE POLICY monitor_receipt_read ON monitor_receipts FOR SELECT USING ({receipt})"
    )
    op.execute(
        f"CREATE POLICY monitor_receipt_write ON monitor_receipts FOR INSERT WITH CHECK ({receipt})"
    )
    op.execute(
        "CREATE POLICY monitoring_worker_approval_read ON approval_requests FOR SELECT "
        f"USING ({SCOPED_WORKER})"
    )


def install_triggers():
    op.execute("""
        CREATE FUNCTION public.enqueue_project_monitoring()
        RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog AS $$
        DECLARE event_key text;
        BEGIN
          IF NEW.project_id IS NULL THEN RETURN NEW; END IF;
          IF TG_TABLE_NAME = 'monitor_preferences' THEN
            IF NOT (NEW.options @> jsonb_build_object('enabled', true)) THEN RETURN NEW; END IF;
            IF TG_OP = 'UPDATE' AND OLD.options @> jsonb_build_object('enabled', true)
              AND OLD.options->'auto_propose' = NEW.options->'auto_propose' THEN RETURN NEW; END IF;
            INSERT INTO public.monitor_jobs (id, organization_id, project_id, kind, key)
            VALUES (gen_random_uuid(), NEW.organization_id, NEW.project_id, 'baseline',
                    gen_random_uuid()::text);
            RETURN NEW;
          ELSIF TG_TABLE_NAME = 'approval_requests' THEN
            IF TG_OP = 'UPDATE' AND NEW.status = OLD.status THEN RETURN NEW; END IF;
            event_key := 'approval:' || NEW.id::text || ':' || NEW.status
                         || ':' || NEW.current_revision::text;
          ELSE
            event_key := 'event:' || NEW.id::text;
          END IF;
          INSERT INTO public.monitor_jobs (id, organization_id, project_id, kind, key)
          SELECT gen_random_uuid(), p.organization_id, p.project_id, 'event', event_key
          FROM public.monitor_preferences p
          WHERE p.organization_id = NEW.organization_id AND p.project_id = NEW.project_id
            AND p.options @> jsonb_build_object('enabled', true, 'events', true)
          ON CONFLICT (organization_id, project_id, kind, key) DO NOTHING;
          RETURN NEW;
        END;
        $$;
        REVOKE EXECUTE ON FUNCTION public.enqueue_project_monitoring() FROM PUBLIC;
        CREATE TRIGGER monitor_preference_event
          AFTER INSERT OR UPDATE OF options ON monitor_preferences
          FOR EACH ROW EXECUTE FUNCTION public.enqueue_project_monitoring();
        CREATE TRIGGER monitor_domain_event AFTER INSERT ON domain_events
          FOR EACH ROW EXECUTE FUNCTION public.enqueue_project_monitoring();
        CREATE TRIGGER monitor_approval_event AFTER INSERT OR UPDATE OF status ON approval_requests
          FOR EACH ROW EXECUTE FUNCTION public.enqueue_project_monitoring();
    """)


def upgrade() -> None:
    op.create_table(
        "monitor_jobs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.String(), nullable=False),
        sa.Column("key", sa.String(), nullable=False),
        sa.Column("status", sa.String(), server_default="queued", nullable=False),
        sa.Column("attempts", sa.Integer(), server_default="0", nullable=False),
        sa.Column("lease", sa.Uuid(), nullable=True),
        sa.Column("error", sa.String(), nullable=True),
        sa.Column("subject_id", sa.Uuid(), nullable=True),
        sa.Column("slot", sa.Date(), nullable=True),
        sa.Column(
            "available_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(
            ["organization_id", "project_id"],
            ["projects.organization_id", "projects.id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("organization_id", "project_id", "kind", "key"),
    )
    op.create_index(
        "ix_monitor_jobs_due", "monitor_jobs", ["status", "available_at", "id"], unique=False
    )
    op.create_table(
        "monitor_notices",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.String(), nullable=False),
        sa.Column("subject_id", sa.Uuid(), nullable=False),
        sa.Column("audience", sa.String(), nullable=False),
        sa.Column("title", sa.String(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(
            ["organization_id", "project_id"],
            ["projects.organization_id", "projects.id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_monitor_notices_workspace_time",
        "monitor_notices",
        ["organization_id", "created_at"],
        unique=False,
    )
    op.create_table(
        "monitor_preferences",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("configured_by", sa.Uuid(), nullable=False),
        sa.Column("timezone", sa.String(), nullable=False),
        sa.Column("options", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("next_daily", sa.DateTime(timezone=True), nullable=True),
        sa.Column("next_weekly", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["configured_by"],
            ["users.id"],
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "project_id"],
            ["projects.organization_id", "projects.id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("organization_id", "project_id"),
    )
    op.create_index(
        op.f("ix_monitor_preferences_next_daily"),
        "monitor_preferences",
        ["next_daily"],
        unique=False,
    )
    op.create_index(
        op.f("ix_monitor_preferences_next_weekly"),
        "monitor_preferences",
        ["next_weekly"],
        unique=False,
    )
    op.create_table(
        "monitor_insights",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("fingerprint", sa.String(), nullable=False),
        sa.Column("code", sa.String(), nullable=False),
        sa.Column("severity", sa.String(), nullable=False),
        sa.Column("title", sa.String(), nullable=False),
        sa.Column("explanation", sa.String(), nullable=False),
        sa.Column("evidence", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("resources", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("recommendation", sa.String(), nullable=True),
        sa.Column("sensitive", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_seen", sa.DateTime(timezone=True), nullable=False),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("notified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("approval_id", sa.Uuid(), nullable=True),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(
            ["organization_id", "approval_id"],
            ["approval_requests.organization_id", "approval_requests.id"],
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "project_id"],
            ["projects.organization_id", "projects.id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("organization_id", "project_id", "fingerprint"),
    )
    op.create_index(
        "ix_monitor_insights_project_time",
        "monitor_insights",
        ["organization_id", "project_id", "last_seen"],
        unique=False,
    )
    op.create_table(
        "monitor_receipts",
        sa.Column("notice_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column(
            "read_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.ForeignKeyConstraint(["notice_id"], ["monitor_notices.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
        ),
        sa.PrimaryKeyConstraint("notice_id", "user_id"),
    )
    op.create_table(
        "monitor_snapshots",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("captured_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("metrics", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(
            ["id"],
            ["monitor_jobs.id"],
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "project_id"],
            ["projects.organization_id", "projects.id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_monitor_snapshots_project_time",
        "monitor_snapshots",
        ["organization_id", "project_id", "captured_at"],
        unique=False,
    )
    op.create_table(
        "monitor_usage",
        sa.Column("job_id", sa.Uuid(), nullable=False),
        sa.Column("attempt", sa.Integer(), nullable=False),
        sa.Column("provider", sa.String(), nullable=False),
        sa.Column("model", sa.String(), nullable=False),
        sa.Column("prompt_version", sa.String(), nullable=False),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("input_tokens", sa.Integer(), nullable=True),
        sa.Column("output_tokens", sa.Integer(), nullable=True),
        sa.Column("estimated_usd", sa.Numeric(precision=18, scale=9), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(
            ["job_id"],
            ["monitor_jobs.id"],
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "project_id"],
            ["projects.organization_id", "projects.id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("job_id", "attempt"),
    )
    op.create_table(
        "monitor_reports",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.String(), nullable=False),
        sa.Column("period_start", sa.Date(), nullable=False),
        sa.Column("period_end", sa.Date(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("content", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(
            ["id"],
            ["monitor_snapshots.id"],
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "project_id"],
            ["projects.organization_id", "projects.id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("organization_id", "project_id", "kind", "period_start"),
    )
    op.create_index(
        "ix_monitor_reports_workspace_time",
        "monitor_reports",
        ["organization_id", "created_at"],
        unique=False,
    )

    install_policies()
    install_triggers()


def downgrade() -> None:
    op.execute("DROP TRIGGER monitor_approval_event ON approval_requests")
    op.execute("DROP TRIGGER monitor_domain_event ON domain_events")
    op.execute("DROP TRIGGER monitor_preference_event ON monitor_preferences")
    op.execute("DROP FUNCTION public.enqueue_project_monitoring()")
    op.execute("DROP POLICY monitoring_worker_approval_read ON approval_requests")
    op.drop_index("ix_monitor_reports_workspace_time", table_name="monitor_reports")
    op.drop_table("monitor_reports")
    op.drop_table("monitor_usage")
    op.drop_index("ix_monitor_snapshots_project_time", table_name="monitor_snapshots")
    op.drop_table("monitor_snapshots")
    op.drop_table("monitor_receipts")
    op.drop_index("ix_monitor_insights_project_time", table_name="monitor_insights")
    op.drop_table("monitor_insights")
    op.drop_index(op.f("ix_monitor_preferences_next_weekly"), table_name="monitor_preferences")
    op.drop_index(op.f("ix_monitor_preferences_next_daily"), table_name="monitor_preferences")
    op.drop_table("monitor_preferences")
    op.drop_index("ix_monitor_notices_workspace_time", table_name="monitor_notices")
    op.drop_table("monitor_notices")
    op.drop_index("ix_monitor_jobs_due", table_name="monitor_jobs")
    op.drop_table("monitor_jobs")
    op.execute("DROP FUNCTION public.monitor_notice_visible(uuid, uuid, text, uuid)")
