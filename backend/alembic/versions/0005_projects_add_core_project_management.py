"""Add core project management"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0005_projects"
down_revision: str | Sequence[str] | None = "0004_secure_invitation_bootstrap"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def enable_policies() -> None:
    actor = "NULLIF(current_setting('operate.actor_id', true), '')::uuid"
    organization = "NULLIF(current_setting('operate.organization_id', true), '')::uuid"
    project = "NULLIF(current_setting('operate.project_id', true), '')::uuid"
    access = "current_setting('operate.project_access', true)"
    tenant = f"organization_id = {organization} AND {actor} IS NOT NULL"
    membership = (
        "SELECT m.id FROM organization_memberships m "
        f"WHERE m.organization_id = {organization} AND m.user_id = {actor}"
    )
    scoped = f"{tenant} AND project_id = {project} AND EXISTS ({membership})"
    readable = f"{scoped} AND {access} IN ('owner', 'editor', 'viewer')"
    visible_project = (
        f"EXISTS (SELECT 1 FROM projects p WHERE p.organization_id = {organization} "
        f"AND p.id = {project})"
    )
    child_read = f"{readable} AND {visible_project}"
    child_write = f"{scoped} AND {visible_project} AND {access} IN ('owner', 'editor')"

    for table in ("projects", "project_members", "milestones", "project_activity_logs"):
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")

    op.execute(
        "CREATE POLICY project_read ON projects FOR SELECT USING ("
        f"{tenant} AND EXISTS (SELECT 1 FROM organization_memberships m "
        f"WHERE m.organization_id = projects.organization_id AND m.user_id = {actor} "
        "AND (m.role = 'owner' OR m.id = projects.owner_membership_id OR EXISTS ("
        "SELECT 1 FROM project_members pm WHERE pm.organization_id = projects.organization_id "
        "AND pm.project_id = projects.id AND pm.membership_id = m.id))))"
    )
    op.execute(
        "CREATE POLICY project_insert ON projects FOR INSERT WITH CHECK ("
        f"{tenant} AND id = {project} AND owner_membership_id IN "
        f"({membership} AND m.role IN ('owner', 'manager')))"
    )
    update = f"{tenant} AND id = {project} AND {access} IN ('owner', 'editor')"
    op.execute(
        "CREATE POLICY project_update ON projects FOR UPDATE "
        f"USING ({update}) WITH CHECK ({update})"
    )

    op.execute(
        "CREATE POLICY member_read ON project_members FOR SELECT USING ("
        f"({readable}) OR ({tenant} AND membership_id IN ({membership})))"
    )
    owner = f"{scoped} AND {access} = 'owner'"
    op.execute(
        f"CREATE POLICY member_write ON project_members USING ({owner}) WITH CHECK ({owner})"
    )
    op.execute(f"CREATE POLICY milestone_read ON milestones FOR SELECT USING ({child_read})")
    op.execute(
        "CREATE POLICY milestone_write ON milestones "
        f"USING ({child_write}) WITH CHECK ({child_write})"
    )
    op.execute(
        f"CREATE POLICY activity_read ON project_activity_logs FOR SELECT USING ({child_read})"
    )
    op.execute(
        "CREATE POLICY activity_append ON project_activity_logs FOR INSERT WITH CHECK "
        f"({child_write} AND actor_id = {actor})"
    )


def upgrade() -> None:
    op.create_table(
        "projects",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("owner_membership_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("description", sa.Text(), server_default="", nullable=False),
        sa.Column("start_date", sa.Date(), nullable=False),
        sa.Column("deadline", sa.Date(), nullable=False),
        sa.Column("priority", sa.String(length=10), server_default="normal", nullable=False),
        sa.Column("status", sa.String(length=12), server_default="planned", nullable=False),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("version", sa.Integer(), server_default="1", nullable=False),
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
            "priority IN ('low', 'normal', 'high', 'urgent')", name="ck_projects_priority"
        ),
        sa.CheckConstraint(
            "status IN ('planned', 'active', 'on_hold', 'completed')", name="ck_projects_status"
        ),
        sa.CheckConstraint("start_date <= deadline", name="ck_projects_dates"),
        sa.ForeignKeyConstraint(
            ["organization_id", "owner_membership_id"],
            ["organization_memberships.organization_id", "organization_memberships.id"],
            name="fk_projects_owner_membership",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("organization_id", "id"),
    )
    op.create_index(
        "ix_projects_workspace_deadline",
        "projects",
        ["organization_id", "deadline", "id"],
        unique=False,
    )
    op.create_index(
        "ix_projects_workspace_owner",
        "projects",
        ["organization_id", "owner_membership_id"],
        unique=False,
    )
    op.create_index(
        "ix_projects_workspace_updated",
        "projects",
        ["organization_id", "archived_at", "updated_at", "id"],
        unique=False,
    )
    op.create_table(
        "milestones",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("description", sa.Text(), server_default="", nullable=False),
        sa.Column("due_date", sa.Date(), nullable=False),
        sa.Column("status", sa.String(length=12), server_default="planned", nullable=False),
        sa.Column("version", sa.Integer(), server_default="1", nullable=False),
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
            "status IN ('planned', 'in_progress', 'completed')", name="ck_milestones_status"
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "project_id"],
            ["projects.organization_id", "projects.id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("organization_id", "project_id", "id"),
    )
    op.create_index(
        "ix_milestones_project_due",
        "milestones",
        ["organization_id", "project_id", "due_date", "id"],
        unique=False,
    )
    op.create_table(
        "project_activity_logs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("actor_id", sa.Uuid(), nullable=False),
        sa.Column("actor_name", sa.String(length=120), nullable=False),
        sa.Column("action", sa.String(length=32), nullable=False),
        sa.Column("target_name", sa.String(length=120), nullable=False),
        sa.Column(
            "occurred_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["actor_id"], ["users.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(
            ["organization_id", "project_id"],
            ["projects.organization_id", "projects.id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_project_activity_recent",
        "project_activity_logs",
        ["organization_id", "project_id", "occurred_at", "id"],
        unique=False,
    )
    op.create_table(
        "project_members",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("membership_id", sa.Uuid(), nullable=False),
        sa.Column("role", sa.String(length=8), nullable=False),
        sa.Column(
            "joined_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.CheckConstraint("role IN ('editor', 'viewer')", name="ck_project_member_role"),
        sa.ForeignKeyConstraint(
            ["organization_id", "membership_id"],
            ["organization_memberships.organization_id", "organization_memberships.id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "project_id"],
            ["projects.organization_id", "projects.id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("organization_id", "project_id", "membership_id"),
    )
    op.create_index(
        "ix_project_members_workspace_member",
        "project_members",
        ["organization_id", "membership_id"],
        unique=False,
    )
    enable_policies()


def downgrade() -> None:
    op.execute("DROP POLICY project_read ON projects")
    op.drop_index("ix_project_members_workspace_member", table_name="project_members")
    op.drop_table("project_members")
    op.drop_index("ix_project_activity_recent", table_name="project_activity_logs")
    op.drop_table("project_activity_logs")
    op.drop_index("ix_milestones_project_due", table_name="milestones")
    op.drop_table("milestones")
    op.drop_index("ix_projects_workspace_updated", table_name="projects")
    op.drop_index("ix_projects_workspace_owner", table_name="projects")
    op.drop_index("ix_projects_workspace_deadline", table_name="projects")
    op.drop_table("projects")
