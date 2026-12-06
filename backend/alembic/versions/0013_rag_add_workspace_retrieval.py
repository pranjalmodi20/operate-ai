"""add workspace retrieval"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op
from app.persistence.rag import Vector

revision: str = "0013_rag"
down_revision: str | Sequence[str] | None = "0012_meetings"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


TRIGGERS = {
    "projects": "name, description",
    "tasks": "title, description, deleted_at",
    "task_comments": "body",
    "chat_messages": "body, deleted_at",
    "documents": "title, latest_number, deleted_at",
    "document_versions": "status",
    "meetings": "title",
    "meeting_transcripts": "segments",
}

ACTOR = "nullif(current_setting('operate.actor_id', true), '')::uuid"
ORG = "nullif(current_setting('operate.organization_id', true), '')::uuid"
ROLE = "current_user = 'operate_rag_worker'"
WORKER = f"({ROLE} AND {ACTOR} IS NULL)"
PROJECT = "nullif(current_setting('operate.rag_project', true), '')::uuid"
RESOURCE = "nullif(current_setting('operate.rag_resource', true), '')::uuid"
SOURCE = "nullif(current_setting('operate.rag_source', true), '')::uuid"
KIND = "current_setting('operate.rag_kind', true)"
DEPENDENCIES = (
    "project_members",
    "organization_memberships",
    "document_grants",
    "chat_channel_members",
    "meeting_participants",
)

WORKER_READS = {
    "projects": f"{KIND} = 'project' AND id = {SOURCE}",
    "tasks": f"{KIND} IN ('task','comment') AND project_id = {PROJECT} AND id = {RESOURCE}",
    "task_comments": f"{KIND} = 'comment' AND project_id = {PROJECT} AND id = {SOURCE}",
    "chat_channels": f"{KIND} = 'message' AND id = {RESOURCE} AND kind <> 'direct'",
    "chat_messages": f"{KIND} = 'message' AND channel_id = {RESOURCE} AND id = {SOURCE}",
    "meetings": f"{KIND} = 'meeting' AND id = {SOURCE}",
    "meeting_transcripts": f"{KIND} = 'meeting' AND meeting_id = {SOURCE}",
    "documents": f"{KIND} = 'document' AND id = {SOURCE}",
    "document_versions": f"{KIND} = 'document' AND document_id = {SOURCE}",
    "document_text": f"{KIND} = 'document' AND document_id = {SOURCE}",
}


def install_security():
    op.execute("""
    CREATE FUNCTION public.rag_can_read(
        tenant uuid, project uuid, kind text, resource uuid, actor uuid
    ) RETURNS boolean LANGUAGE sql STABLE SET search_path = pg_catalog, public AS $$
      SELECT EXISTS (
        SELECT 1 FROM public.organization_memberships m
        WHERE m.organization_id = tenant AND m.user_id = actor
          AND (project IS NULL OR EXISTS (
            SELECT 1 FROM public.projects p
            WHERE p.organization_id = tenant AND p.id = project AND (
                m.role = 'owner' OR p.owner_membership_id = m.id OR EXISTS (
                  SELECT 1 FROM public.project_members pm
                  WHERE pm.organization_id = tenant AND pm.project_id = project
                    AND pm.membership_id = m.id
                )
            )
          ))
          AND CASE kind
            WHEN 'thread' THEN true
            WHEN 'project' THEN project = resource
            WHEN 'task' THEN EXISTS (
              SELECT 1 FROM public.tasks t
              WHERE t.organization_id = tenant AND t.project_id = project
                AND t.id = resource AND t.deleted_at IS NULL
            )
            WHEN 'comment' THEN EXISTS (
              SELECT 1 FROM public.tasks t
              WHERE t.organization_id = tenant AND t.project_id = project
                AND t.id = resource AND t.deleted_at IS NULL
            )
            WHEN 'message' THEN EXISTS (
              SELECT 1 FROM public.chat_channels c
              WHERE c.organization_id = tenant AND c.id = resource
                AND c.project_id IS NOT DISTINCT FROM project AND c.kind <> 'direct'
                AND (NOT c.private OR c.creator_id = actor OR EXISTS (
                  SELECT 1 FROM public.chat_channel_members cm
                  WHERE cm.organization_id = tenant AND cm.channel_id = resource
                    AND cm.user_id = actor
                ))
            )
            WHEN 'document' THEN EXISTS (
              SELECT 1 FROM public.documents d
              WHERE d.organization_id = tenant AND d.id = resource AND d.deleted_at IS NULL
                AND d.project_id IS NOT DISTINCT FROM project
                AND (NOT d.restricted OR d.creator_id = actor OR EXISTS (
                  SELECT 1 FROM public.document_grants g
                  WHERE g.organization_id = tenant AND g.document_id = resource
                    AND g.membership_id = m.id
                ))
            )
            WHEN 'meeting' THEN EXISTS (
              SELECT 1 FROM public.meetings n
              WHERE n.organization_id = tenant AND n.id = resource
                AND n.project_id IS NOT DISTINCT FROM project
                AND (n.creator_id = actor OR EXISTS (
                  SELECT 1 FROM public.meeting_participants mp
                  WHERE mp.organization_id = tenant AND mp.meeting_id = resource
                    AND mp.membership_id = m.id
                ))
            )
            ELSE false
          END
      )
    $$
    """)
    tenant = f"organization_id = {ORG} AND {ACTOR} IS NOT NULL AND NOT ({ROLE})"
    visible = (
        f"{tenant} AND public.rag_can_read("
        f"organization_id, project_id, source_type, access_resource, {ACTOR})"
    )
    for table in ("rag_sources", "rag_chunks", "rag_threads", "rag_turns"):
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        if table != "rag_sources":
            op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
    # The table owner is the trigger function owner. API and worker roles must be non-owners.
    op.execute(
        f"CREATE POLICY rag_source_read ON rag_sources FOR SELECT USING (({visible}) OR {WORKER})"
    )
    op.execute(
        f"CREATE POLICY rag_source_claim ON rag_sources FOR UPDATE "
        f"USING ({WORKER}) WITH CHECK ({WORKER})"
    )
    current = (
        "EXISTS (SELECT 1 FROM rag_sources s WHERE s.organization_id = rag_chunks.organization_id "
        "AND s.source_type = rag_chunks.source_type AND s.source_id = rag_chunks.source_id "
        "AND s.state = 'ready' AND NOT s.deleted AND s.space = rag_chunks.space "
        "AND s.revision = rag_chunks.source_version AND s.indexed_revision = s.revision "
        "AND s.access_resource = rag_chunks.access_resource "
        "AND s.project_id IS NOT DISTINCT FROM rag_chunks.project_id)"
    )
    scoped = (
        f"{WORKER} AND organization_id = {ORG} AND source_type = {KIND} AND source_id = {SOURCE}"
    )
    op.execute(
        f"CREATE POLICY rag_chunk_read ON rag_chunks FOR SELECT "
        f"USING (({visible} AND {current}) OR ({scoped}))"
    )
    op.execute(f"CREATE POLICY rag_chunk_insert ON rag_chunks FOR INSERT WITH CHECK ({scoped})")
    op.execute(f"CREATE POLICY rag_chunk_delete ON rag_chunks FOR DELETE USING ({scoped})")
    thread = (
        f"{tenant} AND user_id = {ACTOR} AND public.rag_can_read("
        f"organization_id, project_id, 'thread', id, {ACTOR})"
    )
    op.execute(f"CREATE POLICY rag_thread_read ON rag_threads FOR SELECT USING ({thread})")
    op.execute(f"CREATE POLICY rag_thread_create ON rag_threads FOR INSERT WITH CHECK ({thread})")
    turn = "EXISTS (SELECT 1 FROM rag_threads t WHERE t.id = rag_turns.thread_id)"
    op.execute(f"CREATE POLICY rag_turn_read ON rag_turns FOR SELECT USING ({turn})")
    op.execute(f"CREATE POLICY rag_turn_create ON rag_turns FOR INSERT WITH CHECK ({turn})")
    for table, predicate in WORKER_READS.items():
        op.execute(
            f"CREATE POLICY rag_worker_read ON {table} FOR SELECT "
            f"USING ({WORKER} AND organization_id = {ORG} AND ({predicate}))"
        )
    for table in (*WORKER_READS, *DEPENDENCIES):
        op.execute(
            f"CREATE POLICY rag_worker_boundary ON {table} AS RESTRICTIVE FOR SELECT "
            f"USING (NOT ({ROLE}) OR {ACTOR} IS NULL)"
        )


def install_triggers():
    op.execute("""
    CREATE FUNCTION public.rag_source_change() RETURNS trigger
    LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $$
    DECLARE row_data jsonb;
            tenant uuid;
            project uuid;
            resource uuid;
            source uuid;
            kind text;
            gone boolean;
    BEGIN
        row_data := CASE WHEN TG_OP = 'DELETE' THEN to_jsonb(OLD) ELSE to_jsonb(NEW) END;
        tenant := (row_data->>'organization_id')::uuid;
        source := (row_data->>'id')::uuid;
        project := (row_data->>'project_id')::uuid;
        gone := TG_OP = 'DELETE' OR row_data->>'deleted_at' IS NOT NULL;
        kind := CASE TG_TABLE_NAME
            WHEN 'projects' THEN 'project'
            WHEN 'tasks' THEN 'task'
            WHEN 'task_comments' THEN 'comment'
            WHEN 'chat_messages' THEN 'message'
            WHEN 'documents' THEN 'document'
            WHEN 'document_versions' THEN 'document'
            WHEN 'meetings' THEN 'meeting'
            WHEN 'meeting_transcripts' THEN 'meeting'
        END;
        IF TG_TABLE_NAME IN ('document_versions', 'meeting_transcripts') THEN
            source := coalesce((row_data->>'document_id')::uuid, (row_data->>'meeting_id')::uuid);
            UPDATE public.rag_sources
            SET revision = revision + 1, state = 'pending', lease = NULL,
                attempts = 0, available_at = now()
            WHERE organization_id = tenant AND source_type = kind AND source_id = source
                AND NOT deleted;
            RETURN NULL;
        END IF;
        resource := source;
        IF kind = 'project' THEN
            project := source;
        ELSIF kind = 'comment' THEN
            resource := (row_data->>'task_id')::uuid;
        ELSIF kind = 'message' THEN
            resource := (row_data->>'channel_id')::uuid;
            IF gone THEN
                UPDATE public.rag_sources
                SET deleted = true, revision = revision + 1, state = 'pending',
                    lease = NULL, attempts = 0, available_at = now()
                WHERE organization_id = tenant AND source_type = kind AND source_id = source;
                RETURN NULL;
            END IF;
            SELECT c.project_id INTO project FROM public.chat_channels c
            WHERE c.organization_id = tenant AND c.id = resource AND c.kind <> 'direct';
            IF NOT FOUND THEN RETURN NULL; END IF;
        END IF;
        INSERT INTO public.rag_sources AS s (
            organization_id, source_type, source_id, project_id, access_resource, deleted
        ) VALUES (tenant, kind, source, project, resource, gone)
        ON CONFLICT (organization_id, source_type, source_id) DO UPDATE
        SET revision = s.revision + 1, state = 'pending', lease = NULL, attempts = 0,
            available_at = now(), deleted = excluded.deleted,
            project_id = excluded.project_id, access_resource = excluded.access_resource;
        IF kind = 'task' AND gone THEN
            UPDATE public.rag_sources SET deleted = true, revision = revision + 1,
                state = 'pending', lease = NULL, attempts = 0, available_at = now()
            WHERE organization_id = tenant AND source_type = 'comment' AND access_resource = source;
        END IF;
        RETURN NULL;
    END;
    $$
    """)
    op.execute("REVOKE ALL ON FUNCTION public.rag_source_change() FROM PUBLIC")
    for table, columns in TRIGGERS.items():
        op.execute(
            f"CREATE TRIGGER rag_source_changed AFTER INSERT OR UPDATE OF {columns} OR DELETE "
            f"ON {table} FOR EACH ROW EXECUTE FUNCTION public.rag_source_change()"
        )


def backfill():
    # These policies are installed and removed inside the same migration transaction.
    tables = (
        "projects",
        "tasks",
        "task_comments",
        "chat_messages",
        "chat_channels",
        "documents",
        "meetings",
    )
    for table in tables:
        op.execute(f"CREATE POLICY rag_migration_read ON {table} FOR SELECT USING (true)")
    op.execute("""
    INSERT INTO rag_sources (organization_id, source_type, source_id, project_id, access_resource)
    SELECT organization_id, 'project', id, id, id FROM projects
    UNION ALL SELECT organization_id, 'task', id, project_id, id
        FROM tasks WHERE deleted_at IS NULL
    UNION ALL SELECT c.organization_id, 'comment', c.id, c.project_id, c.task_id
        FROM task_comments c JOIN tasks t ON t.organization_id = c.organization_id
          AND t.project_id = c.project_id AND t.id = c.task_id
        WHERE t.deleted_at IS NULL
    UNION ALL SELECT m.organization_id, 'message', m.id, c.project_id, c.id
        FROM chat_messages m JOIN chat_channels c ON c.organization_id = m.organization_id
          AND c.id = m.channel_id WHERE c.kind <> 'direct' AND m.deleted_at IS NULL
    UNION ALL SELECT organization_id, 'document', id, project_id, id
        FROM documents WHERE deleted_at IS NULL
    UNION ALL SELECT organization_id, 'meeting', id, project_id, id FROM meetings
    ON CONFLICT DO NOTHING
    """)
    for table in tables:
        op.execute(f"DROP POLICY rag_migration_read ON {table}")


def upgrade() -> None:
    # ### commands auto generated by Alembic - please adjust! ###
    op.create_table(
        "rag_sources",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("source_type", sa.String(length=16), nullable=False),
        sa.Column("source_id", sa.Uuid(), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=True),
        sa.Column("access_resource", sa.Uuid(), nullable=False),
        sa.Column("revision", sa.BigInteger(), server_default="1", nullable=False),
        sa.Column("indexed_revision", sa.BigInteger(), nullable=True),
        sa.Column("space", sa.String(length=128), nullable=True),
        sa.Column("deleted", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("state", sa.String(length=12), server_default="pending", nullable=False),
        sa.Column("attempts", sa.Integer(), server_default="0", nullable=False),
        sa.Column(
            "available_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("lease", sa.Uuid(), nullable=True),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
        ),
        sa.PrimaryKeyConstraint("organization_id", "source_type", "source_id"),
    )
    op.create_index("ix_rag_queue", "rag_sources", ["state", "available_at"], unique=False)
    op.create_table(
        "rag_threads",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_rag_threads_owner",
        "rag_threads",
        ["organization_id", "user_id", "created_at"],
        unique=False,
    )
    op.create_table(
        "rag_chunks",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=True),
        sa.Column("source_type", sa.String(length=16), nullable=False),
        sa.Column("source_id", sa.Uuid(), nullable=False),
        sa.Column("access_resource", sa.Uuid(), nullable=False),
        sa.Column("source_version", sa.BigInteger(), nullable=False),
        sa.Column("space", sa.String(length=128), nullable=False),
        sa.Column("ordinal", sa.Integer(), nullable=False),
        sa.Column("label", sa.String(length=180), nullable=False),
        sa.Column("locator", sa.String(length=100), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("embedding", Vector(), nullable=True),
        sa.Column(
            "search",
            postgresql.TSVECTOR(),
            sa.Computed(
                "to_tsvector('simple'::regconfig, label || ' ' || content)", persisted=True
            ),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "source_type", "source_id"],
            ["rag_sources.organization_id", "rag_sources.source_type", "rag_sources.source_id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_rag_chunks_scope",
        "rag_chunks",
        ["organization_id", "project_id", "space"],
        unique=False,
    )
    op.create_index(
        "ix_rag_chunks_search", "rag_chunks", ["search"], unique=False, postgresql_using="gin"
    )
    op.create_table(
        "rag_turns",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("thread_id", sa.Uuid(), nullable=False),
        sa.Column("question", sa.String(length=1200), nullable=False),
        sa.Column("result", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["thread_id"], ["rag_threads.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_rag_turns_thread", "rag_turns", ["thread_id", "created_at"], unique=False)
    # ### end Alembic commands ###

    install_security()
    install_triggers()
    backfill()


def downgrade() -> None:
    for table in TRIGGERS:
        op.execute(f"DROP TRIGGER rag_source_changed ON {table}")
    op.execute("DROP FUNCTION public.rag_source_change()")
    for table in WORKER_READS:
        op.execute(f"DROP POLICY rag_worker_read ON {table}")
    for table in (*WORKER_READS, *DEPENDENCIES):
        op.execute(f"DROP POLICY rag_worker_boundary ON {table}")
    # ### commands auto generated by Alembic - please adjust! ###
    op.drop_index("ix_rag_turns_thread", table_name="rag_turns")
    op.drop_table("rag_turns")
    op.drop_index("ix_rag_chunks_search", table_name="rag_chunks", postgresql_using="gin")
    op.drop_index("ix_rag_chunks_scope", table_name="rag_chunks")
    op.drop_table("rag_chunks")
    op.drop_index("ix_rag_threads_owner", table_name="rag_threads")
    op.drop_table("rag_threads")
    op.drop_index("ix_rag_queue", table_name="rag_sources")
    op.drop_table("rag_sources")
    # ### end Alembic commands ###
    op.execute("DROP FUNCTION public.rag_can_read(uuid, uuid, text, uuid, uuid)")
