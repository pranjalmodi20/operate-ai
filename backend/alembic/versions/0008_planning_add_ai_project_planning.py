"""Add AI planning runs and workspace-level approvals."""

import runpy
from pathlib import Path

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

from alembic import op

revision = "0008_planning"
down_revision = "0007_approvals"
branch_labels = None
depends_on = None

PARENT = "approval_requests"
CHILDREN = (
    "approval_decisions",
    "approval_executions",
    "approval_audit_logs",
    "approval_revisions",
)
REVISION_KEYS = ("organization_id", "approval_id", "revision")


def drop_policies():
    for table in (PARENT, *CHILDREN):
        for action in ("read", "insert", "update"):
            op.execute(f"DROP POLICY IF EXISTS approval_{action} ON {table}")


def foreign(name, table, target, columns, remote):
    op.create_foreign_key(name, table, target, columns, remote, ondelete="CASCADE")


def create_policies():
    actor = "NULLIF(current_setting('operate.actor_id', true), '')::uuid"
    org = "NULLIF(current_setting('operate.organization_id', true), '')::uuid"
    project = "NULLIF(current_setting('operate.project_id', true), '')::uuid"
    manager = (
        "EXISTS (SELECT 1 FROM organization_memberships m "
        f"WHERE m.organization_id = {org} AND m.user_id = {actor} "
        "AND m.role IN ('owner','manager'))"
    )
    tenant = f"organization_id = {org} AND {actor} IS NOT NULL"
    readable = (
        f"{tenant} AND ((project_id IS NULL AND (initiator_id = {actor} OR {manager})) "
        "OR EXISTS (SELECT 1 FROM projects p "
        "WHERE p.organization_id = approval_requests.organization_id "
        "AND p.id = approval_requests.project_id))"
    )
    scoped = f"{readable} AND (project_id IS NULL OR project_id = {project})"
    op.execute(f"CREATE POLICY approval_read ON {PARENT} FOR SELECT USING ({readable})")
    op.execute(
        f"CREATE POLICY approval_insert ON {PARENT} FOR INSERT "
        f"WITH CHECK ({scoped} AND initiator_id = {actor})"
    )
    update = f"{scoped} AND (initiator_id = {actor} OR {manager})"
    op.execute(
        f"CREATE POLICY approval_update ON {PARENT} FOR UPDATE USING ({update})"
        f" WITH CHECK ({update})"
    )

    for table in CHILDREN:
        parent = (
            f"SELECT 1 FROM approval_requests r WHERE r.organization_id = {table}.organization_id "
            f"AND r.id = {table}.approval_id"
        )
        visible = f"EXISTS ({parent})"
        scoped = f"EXISTS ({parent} AND (r.project_id IS NULL OR r.project_id = {project}))"
        requester = f"EXISTS ({parent} AND r.initiator_id = {actor})"
        op.execute(f"CREATE POLICY approval_read ON {table} FOR SELECT USING ({visible})")
        if table == "approval_revisions":
            insert = f"{scoped} AND author_id = {actor} AND ({requester} OR {manager})"
        elif table == "approval_decisions":
            insert = f"{scoped} AND reviewer_id = {actor} AND {manager} AND NOT ({requester})"
        elif table == "approval_executions":
            insert = f"{scoped} AND {requester} AND status = 'not_started'"
            decided = (
                "EXISTS (SELECT 1 FROM approval_decisions d WHERE "
                "d.organization_id = approval_executions.organization_id "
                "AND d.approval_id = approval_executions.approval_id "
                f"AND d.reviewer_id = {actor} AND d.kind = 'approved')"
            )
            update = f"{scoped} AND {manager} AND {decided}"
            op.execute(
                f"CREATE POLICY approval_update ON {table} FOR UPDATE USING ({update})"
                f" WITH CHECK ({update})"
            )
        else:
            insert = f"{scoped} AND actor_id = {actor}"
        op.execute(f"CREATE POLICY approval_insert ON {table} FOR INSERT WITH CHECK ({insert})")

    op.execute("ALTER TABLE planning_runs ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE planning_runs FORCE ROW LEVEL SECURITY")
    owner = f"{tenant} AND initiator_id = {actor}"
    op.execute(
        "CREATE POLICY planner_read ON planning_runs FOR SELECT USING ("
        f"{owner} OR ({tenant} AND approval_id IS NOT NULL AND {manager}))"
    )
    op.execute(f"CREATE POLICY planner_insert ON planning_runs FOR INSERT WITH CHECK ({owner})")
    op.execute(
        f"CREATE POLICY planner_update ON planning_runs FOR UPDATE USING ({owner})"
        f" WITH CHECK ({owner})"
    )


def upgrade():
    drop_policies()
    for table in CHILDREN:
        # Dropping each child's project column drops its project-qualified constraints.
        op.drop_column(table, "project_id")
    op.drop_constraint(
        "approval_requests_organization_id_project_id_id_key", PARENT, type_="unique"
    )
    op.alter_column(PARENT, "project_id", nullable=True, existing_type=sa.Uuid())
    op.create_unique_constraint("uq_approval_workspace_id", PARENT, ["organization_id", "id"])
    op.create_check_constraint(
        "ck_approval_scope",
        PARENT,
        "(project_id IS NULL) = (action_type = 'workspace_plan_publish')",
    )
    foreign("fk_approval_organization", PARENT, "organizations", ["organization_id"], ["id"])

    for table in ("approval_revisions", "approval_decisions", "approval_executions"):
        keys = REVISION_KEYS if table != "approval_executions" else REVISION_KEYS[:2]
        op.create_primary_key(f"{table}_pkey", table, keys)
    for table in ("approval_revisions", "approval_executions", "approval_audit_logs"):
        foreign(f"fk_{table}_request", table, PARENT, REVISION_KEYS[:2], ["organization_id", "id"])
    for table in ("approval_decisions", "approval_executions"):
        foreign(f"fk_{table}_revision", table, "approval_revisions", REVISION_KEYS, REVISION_KEYS)
    op.create_index(
        "ix_approval_audit_request",
        "approval_audit_logs",
        ["organization_id", "approval_id", "created_at"],
    )

    op.create_table(
        "planning_runs",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "organization_id",
            sa.Uuid(),
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "initiator_id",
            sa.Uuid(),
            sa.ForeignKey("users.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("approval_id", sa.Uuid()),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("version", sa.Integer(), server_default="1", nullable=False),
        sa.Column("prompt_version", sa.String(40), nullable=False),
        sa.Column("provider", sa.String(12)),
        sa.Column("model", sa.String(100)),
        sa.Column("input_data", JSONB, nullable=False),
        sa.Column("roster", JSONB, nullable=False),
        sa.Column("plan", JSONB),
        sa.Column("questions", JSONB, server_default="[]", nullable=False),
        sa.Column("attempts", JSONB, server_default="[]", nullable=False),
        sa.Column("estimated_usd", sa.Numeric(14, 8)),
        sa.Column("error_code", sa.String(50)),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "approval_id"],
            ["approval_requests.organization_id", "approval_requests.id"],
        ),
        sa.CheckConstraint(
            "status IN ('running','clarification','draft','failed')", name="ck_planning_status"
        ),
    )
    op.create_index(
        "ix_planning_owner_runs", "planning_runs", ["organization_id", "initiator_id", "created_at"]
    )
    create_policies()


def downgrade():
    # Older code cannot represent drafts or workspace-level approvals.
    for table in (PARENT, *CHILDREN, "planning_runs"):
        op.execute(f"ALTER TABLE {table} NO FORCE ROW LEVEL SECURITY")
    op.execute("""
        DO $$ BEGIN
            IF EXISTS (SELECT 1 FROM planning_runs)
               OR EXISTS (SELECT 1 FROM approval_requests WHERE project_id IS NULL) THEN
                RAISE EXCEPTION 'Archive Phase 8 data before downgrading';
            END IF;
        END $$;
    """)
    drop_policies()
    op.drop_table("planning_runs")
    op.drop_index("ix_approval_audit_request", table_name="approval_audit_logs")
    for table in ("approval_decisions", "approval_executions"):
        op.drop_constraint(f"fk_{table}_revision", table, type_="foreignkey")
    for table in ("approval_revisions", "approval_executions", "approval_audit_logs"):
        op.drop_constraint(f"fk_{table}_request", table, type_="foreignkey")
    for table in CHILDREN:
        op.add_column(table, sa.Column("project_id", sa.Uuid()))
        op.execute(
            f"UPDATE {table} child SET project_id = r.project_id FROM approval_requests r "
            "WHERE r.id = child.approval_id AND r.organization_id = child.organization_id"
        )
        op.alter_column(table, "project_id", nullable=False, existing_type=sa.Uuid())
    op.drop_constraint("fk_approval_organization", PARENT, type_="foreignkey")
    op.drop_constraint("ck_approval_scope", PARENT, type_="check")
    op.drop_constraint("uq_approval_workspace_id", PARENT, type_="unique")
    op.alter_column(PARENT, "project_id", nullable=False, existing_type=sa.Uuid())
    op.create_unique_constraint(
        "approval_requests_organization_id_project_id_id_key",
        PARENT,
        ["organization_id", "project_id", "id"],
    )
    scoped = ("organization_id", "project_id", "approval_id")
    for table in ("approval_revisions", "approval_decisions", "approval_executions"):
        keys = scoped if table == "approval_executions" else (*scoped, "revision")
        op.drop_constraint(f"{table}_pkey", table, type_="primary")
        op.create_primary_key(f"{table}_pkey", table, keys)
    for table, name in (
        ("approval_revisions", "approval_revisions_organization_id_project_id_approval_id_fkey"),
        ("approval_audit_logs", "approval_audit_logs_organization_id_project_id_approval_id_fkey"),
        ("approval_executions", "approval_executions_organization_id_project_id_approval_i_fkey1"),
    ):
        foreign(name, table, PARENT, scoped, ("organization_id", "project_id", "id"))
    for table, name in (
        ("approval_decisions", "approval_decisions_organization_id_project_id_approval_id__fkey"),
        ("approval_executions", "approval_executions_organization_id_project_id_approval_id_fkey"),
    ):
        targets = (*scoped, "revision")
        foreign(name, table, "approval_revisions", targets, targets)
    op.create_index("ix_approval_audit_request", "approval_audit_logs", [*scoped, "created_at"])
    previous = Path(__file__).with_name("0007_approvals_add_approval_infrastructure.py")
    runpy.run_path(str(previous))["enable_policies"]()
