"""add approval infrastructure"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0007_approvals"
down_revision: str | Sequence[str] | None = "0006_tasks"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


TABLES = (
    "approval_requests",
    "approval_revisions",
    "approval_decisions",
    "approval_executions",
    "approval_audit_logs",
)


def enable_policies() -> None:
    actor = "NULLIF(current_setting('operate.actor_id', true), '')::uuid"
    organization = "NULLIF(current_setting('operate.organization_id', true), '')::uuid"
    project = "NULLIF(current_setting('operate.project_id', true), '')::uuid"
    for table in TABLES:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        readable = (
            f"{table}.organization_id = {organization} AND EXISTS ("
            f"SELECT 1 FROM projects p WHERE p.organization_id = {table}.organization_id "
            f"AND p.id = {table}.project_id)"
        )
        scoped = f"{readable} AND {table}.project_id = {project}"
        manager = (
            f"EXISTS (SELECT 1 FROM organization_memberships m "
            f"WHERE m.organization_id = {table}.organization_id AND m.user_id = {actor} "
            "AND m.role IN ('owner','manager'))"
        )
        op.execute(f"CREATE POLICY approval_read ON {table} FOR SELECT USING ({readable})")
        if table == "approval_requests":
            insert = f"{scoped} AND initiator_id = {actor}"
            update = f"{scoped} AND (initiator_id = {actor} OR {manager})"
        else:
            request_match = (
                f"r.organization_id = {table}.organization_id "
                f"AND r.project_id = {table}.project_id "
                f"AND r.id = {table}.approval_id"
            )
            requester = (
                f"EXISTS (SELECT 1 FROM approval_requests r WHERE {request_match} "
                f"AND r.initiator_id = {actor})"
            )
            insert = f"{scoped} AND actor_id = {actor}"
            update = None
            if table == "approval_revisions":
                insert = f"{scoped} AND author_id = {actor} AND ({requester} OR {manager})"
            elif table == "approval_decisions":
                insert = f"{scoped} AND reviewer_id = {actor} AND {manager} AND NOT ({requester})"
            elif table == "approval_executions":
                insert = f"{scoped} AND {requester} AND status = 'not_started'"
                approved = (
                    "EXISTS (SELECT 1 FROM approval_decisions d WHERE "
                    "d.organization_id = approval_executions.organization_id "
                    "AND d.project_id = approval_executions.project_id "
                    "AND d.approval_id = approval_executions.approval_id "
                    f"AND d.reviewer_id = {actor} AND d.kind = 'approved')"
                )
                update = f"{scoped} AND {manager} AND {approved}"
        op.execute(f"CREATE POLICY approval_insert ON {table} FOR INSERT WITH CHECK ({insert})")
        if update is not None:
            op.execute(
                f"CREATE POLICY approval_update ON {table} FOR UPDATE "
                f"USING ({update}) WITH CHECK ({update})"
            )


def upgrade() -> None:
    op.create_table(
        "approval_requests",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("initiator_id", sa.Uuid(), nullable=False),
        sa.Column("agent_name", sa.String(length=120), nullable=False),
        sa.Column("action_type", sa.String(length=40), nullable=False),
        sa.Column("target_id", sa.Uuid(), nullable=False),
        sa.Column("status", sa.String(length=24), server_default="pending", nullable=False),
        sa.Column("current_revision", sa.Integer(), server_default="1", nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "created_at",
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
        sa.CheckConstraint(
            "status IN ('pending','approved','rejected','changes_requested','expired','cancelled')",
            name="ck_approval_request_status",
        ),
        sa.CheckConstraint("current_revision > 0", name="ck_approval_current_revision"),
        sa.ForeignKeyConstraint(["initiator_id"], ["users.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(
            ["organization_id", "project_id"],
            ["projects.organization_id", "projects.id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("organization_id", "project_id", "id"),
    )
    op.create_index(
        "ix_approval_project_queue",
        "approval_requests",
        ["organization_id", "project_id", "status"],
        unique=False,
    )
    op.create_index(
        "ix_approval_workspace_queue",
        "approval_requests",
        ["organization_id", "created_at", "id"],
        unique=False,
    )
    op.create_table(
        "approval_audit_logs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("approval_id", sa.Uuid(), nullable=False),
        sa.Column("actor_id", sa.Uuid(), nullable=False),
        sa.Column("event", sa.String(length=40), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("code", sa.String(length=64), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["actor_id"], ["users.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(
            ["organization_id", "project_id", "approval_id"],
            [
                "approval_requests.organization_id",
                "approval_requests.project_id",
                "approval_requests.id",
            ],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_approval_audit_request",
        "approval_audit_logs",
        ["organization_id", "project_id", "approval_id", "created_at"],
        unique=False,
    )
    op.create_table(
        "approval_revisions",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("approval_id", sa.Uuid(), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("author_id", sa.Uuid(), nullable=False),
        sa.Column("payload", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("original_state", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("reasoning", sa.Text(), nullable=False),
        sa.Column("evidence", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("affected_resources", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("resource_version", sa.Integer(), nullable=False),
        sa.Column("policy_version", sa.Integer(), nullable=False),
        sa.Column("digest", sa.String(length=64), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("revision > 0 AND resource_version > 0", name="ck_approval_revision"),
        sa.ForeignKeyConstraint(["author_id"], ["users.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(
            ["organization_id", "project_id", "approval_id"],
            [
                "approval_requests.organization_id",
                "approval_requests.project_id",
                "approval_requests.id",
            ],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("organization_id", "project_id", "approval_id", "revision"),
    )
    op.create_table(
        "approval_decisions",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("approval_id", sa.Uuid(), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("reviewer_id", sa.Uuid(), nullable=False),
        sa.Column("reviewer_name", sa.String(length=120), nullable=False),
        sa.Column("kind", sa.String(length=24), nullable=False),
        sa.Column("digest", sa.String(length=64), nullable=False),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "kind IN ('approved','rejected','changes_requested')", name="ck_approval_decision_kind"
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "project_id", "approval_id", "revision"],
            [
                "approval_revisions.organization_id",
                "approval_revisions.project_id",
                "approval_revisions.approval_id",
                "approval_revisions.revision",
            ],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(["reviewer_id"], ["users.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("organization_id", "project_id", "approval_id", "revision"),
    )
    op.create_table(
        "approval_executions",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("approval_id", sa.Uuid(), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=True),
        sa.Column("status", sa.String(length=16), server_default="not_started", nullable=False),
        sa.Column(
            "result", postgresql.JSONB(none_as_null=True, astext_type=sa.Text()), nullable=True
        ),
        sa.Column("error_code", sa.String(length=64), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "(status = 'not_started') = (revision IS NULL)", name="ck_approval_execution_revision"
        ),
        sa.CheckConstraint(
            "status IN ('not_started','executing','executed','failed')",
            name="ck_approval_execution_status",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "project_id", "approval_id", "revision"],
            [
                "approval_revisions.organization_id",
                "approval_revisions.project_id",
                "approval_revisions.approval_id",
                "approval_revisions.revision",
            ],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "project_id", "approval_id"],
            [
                "approval_requests.organization_id",
                "approval_requests.project_id",
                "approval_requests.id",
            ],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("organization_id", "project_id", "approval_id"),
    )
    enable_policies()


def downgrade() -> None:
    op.drop_table("approval_executions")
    op.drop_table("approval_decisions")
    op.drop_table("approval_revisions")
    op.drop_index("ix_approval_audit_request", table_name="approval_audit_logs")
    op.drop_table("approval_audit_logs")
    op.drop_index("ix_approval_workspace_queue", table_name="approval_requests")
    op.drop_index("ix_approval_project_queue", table_name="approval_requests")
    op.drop_table("approval_requests")
