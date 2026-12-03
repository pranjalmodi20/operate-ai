"""add project intelligence outbox and snapshots"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0009_intelligence"
down_revision: str | Sequence[str] | None = "0008_planning"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


WORKER = "current_user = 'operate_intelligence_worker'"
MEMBERSHIP_TABLES = ("organization_memberships", "project_members")
PROJECT_TABLES = ("tasks", "task_assignees", "task_dependencies", "milestones")
WORKER_TABLES = ("projects", *PROJECT_TABLES, "member_availability", "organization_settings")


def policies():
    org = "NULLIF(current_setting('operate.organization_id', true), '')::uuid"
    project = "NULLIF(current_setting('operate.project_id', true), '')::uuid"
    actor = "NULLIF(current_setting('operate.actor_id', true), '')::uuid"
    tenant = f"organization_id = {org}"
    scoped = f"{tenant} AND project_id = {project}"
    for table in ("domain_events", "project_health"):
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        visible = (
            f"{scoped} AND EXISTS (SELECT 1 FROM public.projects p "
            f"WHERE p.organization_id = {table}.organization_id AND p.id = {table}.project_id)"
        )
        reader = f"({WORKER}) OR ({visible})" if table == "domain_events" else visible
        op.execute(f"CREATE POLICY intelligence_read ON {table} FOR SELECT USING ({reader})")
    op.execute(
        "CREATE POLICY intelligence_emit ON domain_events FOR INSERT WITH CHECK ("
        f"({tenant} AND {actor} IS NOT NULL AND processed_at IS NULL) OR "
        f"(({WORKER}) AND {scoped} AND event_type = 'TASK_BLOCKED'))"
    )
    op.execute(
        f"CREATE POLICY intelligence_claim ON domain_events FOR UPDATE USING ({WORKER})"
        f" WITH CHECK ({WORKER})"
    )
    worker_write = f"({WORKER}) AND {scoped}"
    op.execute(
        f"CREATE POLICY intelligence_snapshot_insert ON project_health FOR INSERT "
        f"WITH CHECK ({worker_write})"
    )
    op.execute(
        f"CREATE POLICY intelligence_snapshot_update ON project_health FOR UPDATE "
        f"USING ({worker_write}) WITH CHECK ({worker_write})"
    )
    for table in WORKER_TABLES:
        select_scope = (
            scoped
            if table in PROJECT_TABLES
            else (f"{tenant} AND id = {project}" if table == "projects" else tenant)
        )
        op.execute(
            f"CREATE POLICY intelligence_worker_read ON {table} FOR SELECT "
            f"USING (({WORKER}) AND {select_scope})"
        )

        op.execute(
            f"CREATE POLICY intelligence_service_identity ON {table} AS RESTRICTIVE "
            f"FOR SELECT USING (NOT ({WORKER}) OR {actor} IS NULL)"
        )
    for table in MEMBERSHIP_TABLES:
        op.execute(
            f"CREATE POLICY intelligence_membership_boundary ON {table} AS RESTRICTIVE "
            f"FOR SELECT USING (NOT ({WORKER}))"
        )


def install_triggers():
    op.execute("""
        CREATE FUNCTION public.lock_intelligence_project(workspace uuid, project uuid)
        RETURNS void LANGUAGE sql VOLATILE SET search_path = pg_catalog AS $$
            SELECT pg_advisory_xact_lock(hashtextextended(
                'operate-intelligence:' || workspace::text || ':' || project::text, 0
            ))
        $$;
    """)
    op.execute("""
        CREATE FUNCTION public.emit_intelligence_event(
            workspace uuid, project uuid, event text, subject uuid
        ) RETURNS void LANGUAGE plpgsql SET search_path = pg_catalog AS $$
        BEGIN
            PERFORM public.lock_intelligence_project(workspace, project);
            INSERT INTO public.domain_events (organization_id, project_id, event_type, subject_id)
            VALUES (workspace, project, event, subject);
        END
        $$;
    """)
    op.execute("""
        CREATE FUNCTION public.capture_task_intelligence()
        RETURNS trigger LANGUAGE plpgsql SET search_path = pg_catalog AS $$
        BEGIN
            IF TG_OP = 'DELETE' THEN
                PERFORM public.emit_intelligence_event(
                    OLD.organization_id, OLD.project_id, 'TASK_UPDATED', OLD.id);
                RETURN OLD;
            END IF;
            IF TG_OP = 'INSERT' THEN
                PERFORM public.emit_intelligence_event(
                    NEW.organization_id, NEW.project_id, 'TASK_CREATED', NEW.id);
                IF NEW.status = 'done' THEN
                    PERFORM public.emit_intelligence_event(
                        NEW.organization_id, NEW.project_id, 'TASK_COMPLETED', NEW.id);
                END IF;
            ELSIF NEW IS DISTINCT FROM OLD THEN
                PERFORM public.emit_intelligence_event(
                    NEW.organization_id, NEW.project_id, 'TASK_UPDATED', NEW.id);
                IF NEW.status = 'done' AND OLD.status <> 'done' THEN
                    PERFORM public.emit_intelligence_event(
                        NEW.organization_id, NEW.project_id, 'TASK_COMPLETED', NEW.id);
                END IF;
                IF NEW.due_date IS DISTINCT FROM OLD.due_date THEN
                    PERFORM public.emit_intelligence_event(
                        NEW.organization_id, NEW.project_id, 'DEADLINE_CHANGED', NEW.id);
                END IF;
            END IF;
            RETURN NEW;
        END
        $$;
    """)
    op.execute("""
        CREATE FUNCTION public.capture_project_intelligence()
        RETURNS trigger LANGUAGE plpgsql SET search_path = pg_catalog AS $$
        BEGIN
            IF TG_OP = 'UPDATE' THEN
                IF OLD.deadline IS DISTINCT FROM NEW.deadline THEN
                    PERFORM public.emit_intelligence_event(
                        NEW.organization_id, NEW.id, 'DEADLINE_CHANGED', NEW.id);
                END IF;
            END IF;
            PERFORM public.emit_intelligence_event(
                NEW.organization_id, NEW.id, 'PROJECT_UPDATED', NEW.id);
            RETURN NEW;
        END
        $$;
    """)
    op.execute("""
        CREATE FUNCTION public.capture_related_intelligence()
        RETURNS trigger LANGUAGE plpgsql SET search_path = pg_catalog AS $$
        DECLARE
            entry record;
            kind text;
            subject uuid;
        BEGIN
            IF TG_OP = 'DELETE' THEN entry := OLD; ELSE entry := NEW; END IF;
            kind := TG_ARGV[0];
            IF TG_TABLE_NAME = 'milestones' THEN
                subject := entry.id;
            ELSE
                subject := entry.task_id;
            END IF;
            IF TG_TABLE_NAME = 'task_assignees' AND TG_OP = 'DELETE' THEN
                kind := 'MEMBER_UNASSIGNED';
            END IF;
            PERFORM public.emit_intelligence_event(
                entry.organization_id, entry.project_id, kind, subject);
            RETURN entry;
        END
        $$;
    """)
    op.execute("""
        CREATE FUNCTION public.capture_availability_intelligence()
        RETURNS trigger LANGUAGE plpgsql SET search_path = pg_catalog AS $$
        DECLARE
            entry record;
            affected uuid;
        BEGIN
            IF TG_OP = 'DELETE' THEN entry := OLD; ELSE entry := NEW; END IF;
            IF TG_OP = 'UPDATE' AND NEW.weekly_hours = OLD.weekly_hours THEN RETURN NEW; END IF;
            FOR affected IN SELECT DISTINCT project_id FROM public.task_assignees
                WHERE organization_id = entry.organization_id
                AND membership_id = entry.membership_id ORDER BY project_id
            LOOP
                PERFORM public.emit_intelligence_event(
                    entry.organization_id, affected, 'AVAILABILITY_CHANGED', entry.membership_id);
            END LOOP;
            RETURN entry;
        END
        $$;
    """)
    op.execute("""
        CREATE FUNCTION public.capture_calendar_intelligence()
        RETURNS trigger LANGUAGE plpgsql SET search_path = pg_catalog AS $$
        DECLARE affected uuid;
        BEGIN
            IF NEW.timezone <> OLD.timezone THEN
                FOR affected IN SELECT id FROM public.projects
                    WHERE organization_id = NEW.organization_id ORDER BY id
                LOOP
                    PERFORM public.emit_intelligence_event(
                        NEW.organization_id, affected, 'PROJECT_UPDATED', affected);
                END LOOP;
            END IF;
            RETURN NEW;
        END
        $$;
    """)
    op.execute(
        "CREATE TRIGGER intelligence_capture AFTER INSERT OR UPDATE OR DELETE ON tasks "
        "FOR EACH ROW EXECUTE FUNCTION public.capture_task_intelligence()"
    )
    op.execute(
        "CREATE TRIGGER intelligence_capture AFTER INSERT OR UPDATE OF name, description, "
        "start_date, deadline, status, priority, archived_at, owner_membership_id ON projects "
        "FOR EACH ROW EXECUTE FUNCTION public.capture_project_intelligence()"
    )
    for table, event in (
        ("task_assignees", "MEMBER_ASSIGNED"),
        ("task_dependencies", "DEPENDENCY_CHANGED"),
        ("milestones", "MILESTONE_UPDATED"),
    ):
        updates = " OR UPDATE" if table == "milestones" else ""
        op.execute(
            f"CREATE TRIGGER intelligence_capture AFTER INSERT{updates} OR DELETE ON {table} "
            f"FOR EACH ROW EXECUTE FUNCTION public.capture_related_intelligence('{event}')"
        )
    op.execute(
        "CREATE TRIGGER intelligence_capture AFTER INSERT OR UPDATE OR DELETE "
        "ON member_availability "
        "FOR EACH ROW EXECUTE FUNCTION public.capture_availability_intelligence()"
    )
    op.execute(
        "CREATE TRIGGER intelligence_capture AFTER UPDATE OF timezone ON organization_settings "
        "FOR EACH ROW EXECUTE FUNCTION public.capture_calendar_intelligence()"
    )


def upgrade() -> None:
    op.create_table(
        "domain_events",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("event_type", sa.String(length=32), nullable=False),
        sa.Column("subject_id", sa.Uuid(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "available_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("processed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("dead_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("attempts", sa.Integer(), server_default="0", nullable=False),
        sa.Column("error_code", sa.String(length=40), nullable=True),
        sa.CheckConstraint("attempts >= 0", name="ck_domain_events_attempts"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_domain_events_project",
        "domain_events",
        ["organization_id", "project_id", "created_at"],
        unique=False,
    )
    op.create_index(
        "ix_domain_events_ready",
        "domain_events",
        ["available_at", "created_at", "id"],
        unique=False,
        postgresql_where=sa.text("processed_at IS NULL AND dead_at IS NULL"),
    )
    op.create_table(
        "project_health",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("report", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("calculated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_event_id", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(
            ["organization_id", "project_id"],
            ["projects.organization_id", "projects.id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("organization_id", "project_id"),
    )

    op.execute("ALTER TABLE projects NO FORCE ROW LEVEL SECURITY")
    op.execute(
        "INSERT INTO domain_events (organization_id, project_id, event_type, subject_id) "
        "SELECT organization_id, id, 'PROJECT_UPDATED', id FROM projects"
    )
    op.execute("ALTER TABLE projects FORCE ROW LEVEL SECURITY")
    policies()
    install_triggers()


def downgrade() -> None:
    for table in WORKER_TABLES:
        op.execute(f"DROP TRIGGER IF EXISTS intelligence_capture ON {table}")
        op.execute(f"DROP POLICY intelligence_worker_read ON {table}")
        op.execute(f"DROP POLICY IF EXISTS intelligence_service_identity ON {table}")
    for table in MEMBERSHIP_TABLES:
        op.execute(f"DROP POLICY IF EXISTS intelligence_membership_boundary ON {table}")
    for name in ("task", "project", "related", "availability", "calendar"):
        op.execute(f"DROP FUNCTION public.capture_{name}_intelligence()")
    op.execute("DROP FUNCTION public.emit_intelligence_event(uuid, uuid, text, uuid)")
    op.execute("DROP FUNCTION public.lock_intelligence_project(uuid, uuid)")
    op.drop_table("project_health")
    op.drop_index(
        "ix_domain_events_ready",
        table_name="domain_events",
        postgresql_where=sa.text("processed_at IS NULL AND dead_at IS NULL"),
    )
    op.drop_index("ix_domain_events_project", table_name="domain_events")
    op.drop_table("domain_events")
