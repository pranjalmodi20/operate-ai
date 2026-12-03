"""add workspace collaboration"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0010_chat"
down_revision: str | Sequence[str] | None = "0009_intelligence"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


TABLES = (
    "chat_channels",
    "chat_channel_members",
    "chat_messages",
    "chat_threads",
    "chat_reactions",
    "chat_read_receipts",
    "chat_mentions",
    "chat_notifications",
    "chat_events",
)


def enable_policies() -> None:
    actor = "NULLIF(current_setting('operate.actor_id', true), '')::uuid"
    org = "NULLIF(current_setting('operate.organization_id', true), '')::uuid"
    channel = "NULLIF(current_setting('operate.chat_channel_id', true), '')::uuid"
    project = "NULLIF(current_setting('operate.project_id', true), '')::uuid"
    tenant = f"organization_id = {org} AND {actor} IS NOT NULL"
    member = (
        "SELECT 1 FROM organization_memberships m "
        f"WHERE m.organization_id = {org} AND m.user_id = {actor}"
    )
    parent = (
        "project_id IS NULL OR EXISTS (SELECT 1 FROM projects p "
        "WHERE p.organization_id = chat_channels.organization_id "
        "AND p.id = chat_channels.project_id)"
    )
    for table in TABLES:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")

    def read(table, rule):
        op.execute(f"CREATE POLICY chat_read ON {table} FOR SELECT USING ({rule})")

    def write(table, rule, *methods):
        for method in methods:
            using = "" if method == "INSERT" else f"USING ({rule})"
            check = "" if method == "DELETE" else f"WITH CHECK ({rule})"
            op.execute(
                f"CREATE POLICY chat_{method.lower()} ON {table} FOR {method} {using} {check}"
            )

    read(
        "chat_channels",
        f"{tenant} AND EXISTS ({member}) AND ({parent}) AND ("
        f"(kind = 'direct' AND {actor} IN (dm_a, dm_b)) OR "
        "(kind != 'direct' AND (NOT private OR "
        f"creator_id = {actor} OR EXISTS (SELECT 1 FROM chat_channel_members cm "
        "WHERE cm.organization_id = chat_channels.organization_id "
        f"AND cm.channel_id = chat_channels.id AND cm.user_id = {actor}))))",
    )
    write(
        "chat_channels",
        f"{tenant} AND id = {channel} AND creator_id = {actor} AND EXISTS ({member}) "
        f"AND ({parent}) AND ("
        f"(kind = 'direct' AND {actor} IN (dm_a, dm_b)) OR "
        f"(kind = 'organization' AND EXISTS ({member} AND m.role IN ('owner', 'manager'))) OR "
        f"(kind = 'project' AND project_id = {project} "
        "AND current_setting('operate.project_access', true) IN ('owner', 'editor')))",
        "INSERT",
    )

    # Channel visibility refers to the caller's channel membership. Keep this policy independent
    # of chat_channels to avoid recursive policy evaluation.
    read("chat_channel_members", f"{tenant} AND (user_id = {actor} OR channel_id = {channel})")
    write(
        "chat_channel_members",
        f"{tenant} AND channel_id = {channel} "
        "AND current_setting('operate.chat_manage', true) = 'yes'",
        "INSERT",
        "DELETE",
    )

    for table in TABLES[2:]:
        channel_is_visible = (
            "EXISTS (SELECT 1 FROM chat_channels c "
            f"WHERE c.organization_id = {table}.organization_id AND c.id = {table}.channel_id)"
        )
        readable = f"{tenant} AND {channel_is_visible}"
        scoped = f"{readable} AND channel_id = {channel}"
        own = f"{scoped} AND user_id = {actor}"
        if table == "chat_notifications":
            read(table, f"{readable} AND user_id = {actor}")
        elif table == "chat_read_receipts":
            read(
                table,
                f"{readable} AND (user_id = {actor} OR EXISTS (SELECT 1 FROM chat_channels c "
                "WHERE c.organization_id = chat_read_receipts.organization_id "
                "AND c.id = chat_read_receipts.channel_id AND c.kind = 'direct'))",
            )
        else:
            read(table, readable)

        match table:
            case "chat_messages":
                write(table, f"{scoped} AND author_id = {actor}", "INSERT", "UPDATE")
            case "chat_threads":
                write(table, scoped, "INSERT")
            case "chat_reactions":
                write(table, own, "INSERT", "DELETE")
            case "chat_read_receipts":
                write(table, own, "INSERT", "UPDATE")
            case "chat_events":
                write(table, f"{scoped} AND actor_id = {actor}", "INSERT")
            case "chat_notifications" | "chat_mentions":
                author = (
                    "EXISTS (SELECT 1 FROM chat_messages m "
                    f"WHERE m.organization_id = {table}.organization_id "
                    f"AND m.channel_id = {table}.channel_id "
                    f"AND m.id = {table}.message_id AND m.author_id = {actor})"
                )
                write(table, f"{scoped} AND {author}", "INSERT")
                if table == "chat_notifications":
                    write(table, own, "UPDATE")
                else:
                    write(table, f"{scoped} AND {author}", "DELETE")


def upgrade() -> None:
    # ### commands auto generated by Alembic - please adjust! ###
    op.create_table(
        "chat_channels",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=True),
        sa.Column("creator_id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.String(length=12), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("private", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("dm_a", sa.Uuid(), nullable=True),
        sa.Column("dm_b", sa.Uuid(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "(kind = 'direct' AND private AND dm_a IS NOT NULL AND dm_b IS NOT NULL "
            "AND dm_a < dm_b) OR "
            "(kind <> 'direct' AND dm_a IS NULL AND dm_b IS NULL)",
            name="ck_chat_direct_pair",
        ),
        sa.CheckConstraint(
            "(kind = 'project') = (project_id IS NOT NULL)", name="ck_chat_channel_project"
        ),
        sa.CheckConstraint(
            "kind IN ('organization','project','direct')", name="ck_chat_channel_kind"
        ),
        sa.ForeignKeyConstraint(["creator_id"], ["users.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["dm_a"], ["users.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["dm_b"], ["users.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(
            ["organization_id", "project_id"],
            ["projects.organization_id", "projects.id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("organization_id", "id"),
    )
    op.create_index(
        "ix_chat_channels_workspace",
        "chat_channels",
        ["organization_id", "created_at", "id"],
        unique=False,
    )
    op.create_index(
        "uq_chat_direct_pair",
        "chat_channels",
        ["organization_id", "dm_a", "dm_b"],
        unique=True,
        postgresql_where=sa.text("kind = 'direct'"),
    )
    op.create_table(
        "chat_channel_members",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("channel_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column(
            "joined_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "channel_id"],
            ["chat_channels.organization_id", "chat_channels.id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "user_id"],
            ["organization_memberships.organization_id", "organization_memberships.user_id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("organization_id", "channel_id", "user_id"),
    )
    op.create_table(
        "chat_events",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("channel_id", sa.Uuid(), nullable=False),
        sa.Column("message_id", sa.Uuid(), nullable=True),
        sa.Column("actor_id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.String(length=32), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["actor_id"], ["users.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(
            ["organization_id", "channel_id"],
            ["chat_channels.organization_id", "chat_channels.id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_chat_events_tenant",
        "chat_events",
        ["organization_id", "created_at", "id"],
        unique=False,
    )
    op.create_table(
        "chat_messages",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("channel_id", sa.Uuid(), nullable=False),
        sa.Column("author_id", sa.Uuid(), nullable=False),
        sa.Column("client_id", sa.Uuid(), nullable=False),
        sa.Column("sequence", sa.BigInteger(), nullable=False),
        sa.Column("thread_root_id", sa.Uuid(), nullable=True),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("version", sa.Integer(), server_default="1", nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("edited_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("body <> '' OR deleted_at IS NOT NULL", name="ck_chat_message_content"),
        sa.CheckConstraint("sequence > 0 AND version > 0", name="ck_chat_message_sequence"),
        sa.ForeignKeyConstraint(["author_id"], ["users.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(
            ["organization_id", "channel_id", "thread_root_id"],
            ["chat_messages.organization_id", "chat_messages.channel_id", "chat_messages.id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "channel_id"],
            ["chat_channels.organization_id", "chat_channels.id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("organization_id", "channel_id", "author_id", "client_id"),
        sa.UniqueConstraint("organization_id", "channel_id", "id"),
        sa.UniqueConstraint("organization_id", "channel_id", "sequence"),
    )
    op.create_index(
        "ix_chat_messages_thread",
        "chat_messages",
        ["organization_id", "channel_id", "thread_root_id", "sequence"],
        unique=False,
    )
    op.create_table(
        "chat_read_receipts",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("channel_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("sequence", sa.BigInteger(), nullable=False),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("sequence >= 0", name="ck_chat_read_receipt_sequence"),
        sa.ForeignKeyConstraint(
            ["organization_id", "channel_id"],
            ["chat_channels.organization_id", "chat_channels.id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "user_id"],
            ["organization_memberships.organization_id", "organization_memberships.user_id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("organization_id", "channel_id", "user_id"),
    )
    op.create_table(
        "chat_mentions",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("channel_id", sa.Uuid(), nullable=False),
        sa.Column("message_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(
            ["organization_id", "channel_id", "message_id"],
            ["chat_messages.organization_id", "chat_messages.channel_id", "chat_messages.id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("organization_id", "channel_id", "message_id", "user_id"),
    )
    op.create_table(
        "chat_notifications",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("channel_id", sa.Uuid(), nullable=False),
        sa.Column("message_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.String(length=10), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("read_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "kind IN ('mention','direct','reply')", name="ck_chat_notification_kind"
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "channel_id", "message_id"],
            ["chat_messages.organization_id", "chat_messages.channel_id", "chat_messages.id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "user_id"],
            ["organization_memberships.organization_id", "organization_memberships.user_id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("organization_id", "channel_id", "message_id", "user_id"),
    )
    op.create_index(
        "ix_chat_notifications_inbox",
        "chat_notifications",
        ["organization_id", "user_id", "created_at", "id"],
        unique=False,
    )
    op.create_table(
        "chat_reactions",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("channel_id", sa.Uuid(), nullable=False),
        sa.Column("message_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.String(length=12), nullable=False),
        sa.CheckConstraint("kind IN ('like','celebrate','thanks')", name="ck_chat_reaction_kind"),
        sa.ForeignKeyConstraint(
            ["organization_id", "channel_id", "message_id"],
            ["chat_messages.organization_id", "chat_messages.channel_id", "chat_messages.id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "user_id"],
            ["organization_memberships.organization_id", "organization_memberships.user_id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("organization_id", "channel_id", "message_id", "user_id", "kind"),
    )
    op.create_table(
        "chat_threads",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("channel_id", sa.Uuid(), nullable=False),
        sa.Column("root_id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "channel_id", "root_id"],
            ["chat_messages.organization_id", "chat_messages.channel_id", "chat_messages.id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("organization_id", "channel_id", "root_id"),
    )
    # ### end Alembic commands ###

    enable_policies()


def downgrade() -> None:
    for table in TABLES:
        op.execute(f"DROP POLICY chat_read ON {table}")
    # ### commands auto generated by Alembic - please adjust! ###
    op.drop_table("chat_threads")
    op.drop_table("chat_reactions")
    op.drop_index("ix_chat_notifications_inbox", table_name="chat_notifications")
    op.drop_table("chat_notifications")
    op.drop_table("chat_mentions")
    op.drop_table("chat_read_receipts")
    op.drop_index("ix_chat_messages_thread", table_name="chat_messages")
    op.drop_table("chat_messages")
    op.drop_index("ix_chat_events_tenant", table_name="chat_events")
    op.drop_table("chat_events")
    op.drop_table("chat_channel_members")
    op.drop_index(
        "uq_chat_direct_pair",
        table_name="chat_channels",
        postgresql_where=sa.text("kind = 'direct'"),
    )
    op.drop_index("ix_chat_channels_workspace", table_name="chat_channels")
    op.drop_table("chat_channels")
    # ### end Alembic commands ###
