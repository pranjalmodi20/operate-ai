"""add task delay prediction history"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0016_predictions"
down_revision: str | Sequence[str] | None = "0015_monitoring"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


WORKER = "current_user = 'operate_intelligence_worker'"
TRAINER = "current_user = 'operate_prediction_trainer'"
ORG = "NULLIF(current_setting('operate.organization_id', true), '')::uuid"
PROJECT = "NULLIF(current_setting('operate.project_id', true), '')::uuid"
ACTOR = "NULLIF(current_setting('operate.actor_id', true), '')::uuid"
SCOPED = f"organization_id = {ORG} AND project_id = {PROJECT}"
WORKER_PROJECT = f"({WORKER}) AND {SCOPED} AND {ACTOR} IS NULL"


def policies():
    for table in ("prediction_schedule", "prediction_outcomes", "prediction_snapshots"):
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE prediction_snapshots FORCE ROW LEVEL SECURITY")
    op.execute(f"CREATE POLICY prediction_scan ON prediction_schedule FOR SELECT USING ({WORKER})")
    op.execute(
        f"CREATE POLICY prediction_advance ON prediction_schedule FOR UPDATE "
        f"USING ({WORKER}) WITH CHECK ({WORKER})"
    )
    workspace_export = f"({TRAINER}) AND organization_id = {ORG}"
    project_read = (
        f"{SCOPED} AND NOT ({WORKER}) AND {ACTOR} IS NOT NULL AND "
        f"public.monitor_notice_visible(organization_id, project_id, 'project_members', {ACTOR})"
    )
    op.execute(
        "CREATE POLICY prediction_observation_read ON prediction_outcomes FOR SELECT USING "
        f"(({WORKER_PROJECT}) OR ({workspace_export}) OR ({project_read}))"
    )
    op.execute(
        "CREATE POLICY prediction_snapshot_read ON prediction_snapshots FOR SELECT USING "
        f"(({WORKER_PROJECT}) OR ({workspace_export}))"
    )
    op.execute(
        "CREATE POLICY prediction_snapshot_capture ON prediction_snapshots FOR INSERT "
        f"WITH CHECK ({WORKER_PROJECT})"
    )
    op.execute(
        f"CREATE POLICY prediction_worker_subtasks ON subtasks FOR SELECT USING ({WORKER_PROJECT})"
    )


def triggers():
    op.execute("""
        CREATE FUNCTION public.enqueue_prediction_capture()
        RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog AS $$
        BEGIN
            INSERT INTO public.prediction_schedule (organization_id, project_id)
            VALUES (NEW.organization_id, NEW.id) ON CONFLICT DO NOTHING;
            RETURN NEW;
        END;
        $$;
        CREATE FUNCTION public.record_prediction_outcome()
        RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog AS $$
        BEGIN
            INSERT INTO public.prediction_outcomes (
                organization_id, project_id, task_id, status, deleted
            )
            VALUES (
                NEW.organization_id, NEW.project_id, NEW.id,
                CASE WHEN NEW.status IS DISTINCT FROM OLD.status THEN NEW.status END,
                NEW.deleted_at IS NOT NULL
            );
            RETURN NEW;
        EXCEPTION WHEN foreign_key_violation THEN
            -- A task removed in this transaction also loses its snapshots.
            RETURN NEW;
        END;
        $$;
        REVOKE EXECUTE ON FUNCTION public.enqueue_prediction_capture() FROM PUBLIC;
        REVOKE EXECUTE ON FUNCTION public.record_prediction_outcome() FROM PUBLIC;
        CREATE TRIGGER project_prediction_capture AFTER INSERT ON projects
            FOR EACH ROW EXECUTE FUNCTION public.enqueue_prediction_capture();
        CREATE CONSTRAINT TRIGGER task_prediction_outcome AFTER UPDATE ON tasks
            DEFERRABLE INITIALLY DEFERRED FOR EACH ROW
            WHEN (OLD.status IS DISTINCT FROM NEW.status
                  OR OLD.deleted_at IS DISTINCT FROM NEW.deleted_at)
            EXECUTE FUNCTION public.record_prediction_outcome();
        SET LOCAL row_security = off;
        INSERT INTO public.prediction_schedule (organization_id, project_id)
            SELECT organization_id, id FROM public.projects ON CONFLICT DO NOTHING;
        SET LOCAL row_security = on;
    """)


def upgrade() -> None:
    op.create_table(
        "prediction_schedule",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column(
            "next_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "project_id"],
            ["projects.organization_id", "projects.id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("organization_id", "project_id"),
    )
    op.create_index(
        "ix_prediction_schedule_due", "prediction_schedule", ["next_at", "project_id"], unique=False
    )
    op.create_table(
        "prediction_outcomes",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("task_id", sa.Uuid(), nullable=False),
        sa.Column(
            "observed_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("clock_timestamp()"),
            nullable=False,
        ),
        sa.Column("status", sa.String(), nullable=True),
        sa.Column("deleted", sa.Boolean(), nullable=False),
        sa.ForeignKeyConstraint(
            ["organization_id", "project_id", "task_id"],
            ["tasks.organization_id", "tasks.project_id", "tasks.id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_prediction_outcomes_task_time",
        "prediction_outcomes",
        ["organization_id", "project_id", "task_id", "observed_at", "id"],
        unique=False,
    )
    op.create_table(
        "prediction_snapshots",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("task_id", sa.Uuid(), nullable=False),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("captured_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("deadline_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("features", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("rule_flag", sa.Boolean(), nullable=False),
        sa.Column("feature_version", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(
            ["organization_id", "project_id", "task_id"],
            ["tasks.organization_id", "tasks.project_id", "tasks.id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("organization_id", "project_id", "task_id", "day"),
    )
    op.create_index(
        "ix_prediction_snapshots_timeline",
        "prediction_snapshots",
        ["organization_id", "captured_at", "task_id"],
        unique=False,
    )

    policies()
    triggers()


def downgrade() -> None:
    op.execute("DROP TRIGGER task_prediction_outcome ON tasks")
    op.execute("DROP TRIGGER project_prediction_capture ON projects")
    op.execute("DROP FUNCTION public.record_prediction_outcome()")
    op.execute("DROP FUNCTION public.enqueue_prediction_capture()")
    op.execute("DROP POLICY prediction_worker_subtasks ON subtasks")
    op.drop_index("ix_prediction_snapshots_timeline", table_name="prediction_snapshots")
    op.drop_table("prediction_snapshots")
    op.drop_index("ix_prediction_outcomes_task_time", table_name="prediction_outcomes")
    op.drop_table("prediction_outcomes")
    op.drop_index("ix_prediction_schedule_due", table_name="prediction_schedule")
    op.drop_table("prediction_schedule")
