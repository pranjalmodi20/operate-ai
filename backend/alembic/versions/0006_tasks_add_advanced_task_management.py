"""add advanced task management"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0006_tasks"
down_revision: str | Sequence[str] | None = "0005_projects"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


TABLES = (
    "tasks",
    "task_assignees",
    "subtasks",
    "task_comments",
    "task_attachments",
    "task_dependencies",
    "task_activity",
)


def enable_policies() -> None:
    organization = "NULLIF(current_setting('operate.organization_id', true), '')::uuid"
    project = "NULLIF(current_setting('operate.project_id', true), '')::uuid"
    actor = "NULLIF(current_setting('operate.actor_id', true), '')::uuid"
    for table in TABLES:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        relation = f"p.organization_id = {table}.organization_id AND p.id = {table}.project_id"
        tenant = f"{table}.organization_id = {organization}"
        readable = f"{tenant} AND EXISTS (SELECT 1 FROM projects p WHERE {relation})"
        writable = (
            f"{tenant} AND {table}.project_id = {project} AND EXISTS ("
            f"SELECT 1 FROM projects p JOIN organization_memberships m "
            f"ON m.organization_id = p.organization_id AND m.user_id = {actor} "
            f"WHERE {relation} AND p.archived_at IS NULL AND (m.role = 'owner' "
            "OR m.id = p.owner_membership_id OR EXISTS ("
            "SELECT 1 FROM project_members pm "
            "WHERE pm.organization_id = p.organization_id AND pm.project_id = p.id "
            "AND pm.membership_id = m.id AND pm.role = 'editor')))"
        )
        op.execute(f"CREATE POLICY task_read ON {table} FOR SELECT USING ({readable})")
        if table == "tasks":
            op.execute(f"CREATE POLICY task_insert ON {table} FOR INSERT WITH CHECK ({writable})")
            op.execute(
                f"CREATE POLICY task_update ON {table} FOR UPDATE "
                f"USING ({writable}) WITH CHECK ({writable})"
            )
        elif table == "task_activity":
            op.execute(
                f"CREATE POLICY task_append ON {table} FOR INSERT "
                f"WITH CHECK ({writable} AND actor_id = {actor})"
            )
        else:
            op.execute(
                f"CREATE POLICY task_write ON {table} USING ({writable}) WITH CHECK ({writable})"
            )


def upgrade() -> None:
    op.create_table(
        "tasks",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("title", sa.String(length=120), nullable=False),
        sa.Column("description", sa.Text(), server_default="", nullable=False),
        sa.Column("priority", sa.String(length=10), server_default="normal", nullable=False),
        sa.Column("status", sa.String(length=12), server_default="backlog", nullable=False),
        sa.Column("estimated_minutes", sa.Integer(), nullable=True),
        sa.Column("start_date", sa.Date(), nullable=True),
        sa.Column("due_date", sa.Date(), nullable=True),
        sa.Column("completion_percentage", sa.Integer(), server_default="0", nullable=False),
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
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "completion_percentage BETWEEN 0 AND 100 AND "
            "((status = 'done') = (completion_percentage = 100))",
            name="ck_tasks_completion",
        ),
        sa.CheckConstraint(
            "priority IN ('low','normal','high','urgent')", name="ck_tasks_priority"
        ),
        sa.CheckConstraint(
            "status IN ('backlog', 'todo', 'in_progress', 'in_review', 'done')",
            name="ck_tasks_status",
        ),
        sa.CheckConstraint("estimated_minutes BETWEEN 1 AND 100000", name="ck_tasks_effort"),
        sa.CheckConstraint("start_date <= due_date", name="ck_tasks_dates"),
        sa.ForeignKeyConstraint(
            ["organization_id", "project_id"],
            ["projects.organization_id", "projects.id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("organization_id", "project_id", "id"),
    )
    op.create_index(
        "ix_tasks_project_status",
        "tasks",
        ["organization_id", "project_id", "status", "id"],
        unique=False,
    )
    op.create_index(
        "ix_tasks_workspace_due", "tasks", ["organization_id", "due_date", "id"], unique=False
    )
    op.create_table(
        "subtasks",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("task_id", sa.Uuid(), nullable=False),
        sa.Column("title", sa.String(length=120), nullable=False),
        sa.Column("completed", sa.Boolean(), server_default="false", nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "project_id", "task_id"],
            ["tasks.organization_id", "tasks.project_id", "tasks.id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_subtasks_task",
        "subtasks",
        ["organization_id", "project_id", "task_id", "created_at"],
        unique=False,
    )
    op.create_table(
        "task_activity",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("task_id", sa.Uuid(), nullable=False),
        sa.Column("actor_id", sa.Uuid(), nullable=False),
        sa.Column("actor_name", sa.String(length=120), nullable=False),
        sa.Column("action", sa.String(length=32), nullable=False),
        sa.Column("previous_value", sa.String(length=180), nullable=True),
        sa.Column("next_value", sa.String(length=180), nullable=True),
        sa.Column("subject_membership_id", sa.Uuid(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["actor_id"], ["users.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(
            ["organization_id", "project_id", "task_id"],
            ["tasks.organization_id", "tasks.project_id", "tasks.id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_task_activity_recent",
        "task_activity",
        ["organization_id", "project_id", "task_id", "created_at"],
        unique=False,
    )
    op.create_table(
        "task_assignees",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("task_id", sa.Uuid(), nullable=False),
        sa.Column("membership_id", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(
            ["organization_id", "project_id", "membership_id"],
            [
                "project_members.organization_id",
                "project_members.project_id",
                "project_members.membership_id",
            ],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "project_id", "task_id"],
            ["tasks.organization_id", "tasks.project_id", "tasks.id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("organization_id", "project_id", "task_id", "membership_id"),
    )
    op.create_index(
        "ix_task_assignees_member",
        "task_assignees",
        ["organization_id", "membership_id", "project_id"],
        unique=False,
    )
    op.create_table(
        "task_attachments",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("task_id", sa.Uuid(), nullable=False),
        sa.Column("uploaded_by", sa.Uuid(), nullable=False),
        sa.Column("filename", sa.String(length=180), nullable=False),
        sa.Column("size", sa.Integer(), nullable=False),
        sa.Column("content", sa.LargeBinary(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "size BETWEEN 1 AND 5242880 AND size = octet_length(content)",
            name="ck_task_attachments_size",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "project_id", "task_id"],
            ["tasks.organization_id", "tasks.project_id", "tasks.id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(["uploaded_by"], ["users.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_task_attachments_task",
        "task_attachments",
        ["organization_id", "project_id", "task_id"],
        unique=False,
    )
    op.create_table(
        "task_comments",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("task_id", sa.Uuid(), nullable=False),
        sa.Column("author_id", sa.Uuid(), nullable=False),
        sa.Column("author_name", sa.String(length=120), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["author_id"], ["users.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(
            ["organization_id", "project_id", "task_id"],
            ["tasks.organization_id", "tasks.project_id", "tasks.id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_task_comments_task",
        "task_comments",
        ["organization_id", "project_id", "task_id", "created_at"],
        unique=False,
    )
    op.create_table(
        "task_dependencies",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("task_id", sa.Uuid(), nullable=False),
        sa.Column("prerequisite_id", sa.Uuid(), nullable=False),
        sa.CheckConstraint("task_id <> prerequisite_id", name="ck_task_dependencies_distinct"),
        sa.ForeignKeyConstraint(
            ["organization_id", "project_id", "prerequisite_id"],
            ["tasks.organization_id", "tasks.project_id", "tasks.id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "project_id", "task_id"],
            ["tasks.organization_id", "tasks.project_id", "tasks.id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("organization_id", "project_id", "task_id", "prerequisite_id"),
    )
    op.create_index(
        "ix_task_dependencies_prerequisite",
        "task_dependencies",
        ["organization_id", "project_id", "prerequisite_id"],
        unique=False,
    )
    enable_policies()


def downgrade() -> None:
    op.drop_index("ix_task_dependencies_prerequisite", table_name="task_dependencies")
    op.drop_table("task_dependencies")
    op.drop_index("ix_task_comments_task", table_name="task_comments")
    op.drop_table("task_comments")
    op.drop_index("ix_task_attachments_task", table_name="task_attachments")
    op.drop_table("task_attachments")
    op.drop_index("ix_task_assignees_member", table_name="task_assignees")
    op.drop_table("task_assignees")
    op.drop_index("ix_task_activity_recent", table_name="task_activity")
    op.drop_table("task_activity")
    op.drop_index("ix_subtasks_task", table_name="subtasks")
    op.drop_table("subtasks")
    op.drop_index("ix_tasks_workspace_due", table_name="tasks")
    op.drop_index("ix_tasks_project_status", table_name="tasks")
    op.drop_table("tasks")
