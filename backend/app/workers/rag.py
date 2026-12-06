from dataclasses import dataclass
from datetime import timedelta
from uuid import UUID, uuid4

from sqlalchemy import and_, cast, delete, literal, or_, select, text
from sqlalchemy.orm import Session

from app.ai import rag
from app.ai.providers import ProviderError
from app.core.logging import logger
from app.domain import organizations
from app.persistence.chat import Channel, Message
from app.persistence.documents import Document, DocumentText, DocumentVersion
from app.persistence.identity import utcnow
from app.persistence.meetings import Meeting, MeetingTranscript
from app.persistence.projects import Project
from app.persistence.rag import RagChunk, RagSource, Vector
from app.persistence.tasks import Task, TaskComment

MAX_ATTEMPTS = 4
BATCH_SIZE = 16


@dataclass(frozen=True)
class Claim:
    organization_id: UUID
    project_id: UUID | None
    source_type: str
    source_id: UUID
    access_resource: UUID
    revision: int
    lease: UUID
    deleted: bool

    @property
    def key(self):
        return self.organization_id, self.source_type, self.source_id


def bind(db, row):
    organizations.set_scope(db, row.organization_id)
    db.execute(
        text(
            "SELECT set_config('operate.rag_project', :project, true), "
            "set_config('operate.rag_kind', :kind, true), "
            "set_config('operate.rag_resource', :resource, true), "
            "set_config('operate.rag_source', :source, true)"
        ),
        {
            "project": str(row.project_id) if row.project_id else "",
            "kind": row.source_type,
            "resource": str(row.access_resource),
            "source": str(row.source_id),
        },
    )


def claim_next(engine, space):
    with Session(engine) as db, db.begin():
        now = utcnow()
        row = db.scalar(
            select(RagSource)
            .where(
                or_(
                    and_(
                        RagSource.state.in_(("pending", "indexing")), RagSource.available_at <= now
                    ),
                    and_(
                        RagSource.state.in_(("ready", "failed")),
                        RagSource.space != space,
                        ~RagSource.deleted,
                    ),
                )
            )
            .order_by(RagSource.available_at, RagSource.organization_id, RagSource.source_id)
            .limit(1)
            .with_for_update(skip_locked=True)
        )
        if row is None:
            return None
        if row.space != space:
            row.attempts = 0
        row.space = space
        if row.attempts >= MAX_ATTEMPTS:
            row.state = "failed"
            row.lease = None
            return None
        row.state = "indexing"
        row.attempts += 1
        row.lease = uuid4()
        row.available_at = now + timedelta(minutes=7)
        return Claim(
            row.organization_id,
            row.project_id,
            row.source_type,
            row.source_id,
            row.access_resource,
            row.revision,
            row.lease,
            row.deleted,
        )


def get(db, model, item, source):
    return db.scalar(
        select(model).where(model.organization_id == source.organization_id, model.id == item)
    )


def document(db, source):
    doc = get(db, Document, source.source_id, source)
    if not doc or doc.deleted_at:
        return "", []
    version = db.scalar(
        select(DocumentVersion.id).where(
            DocumentVersion.organization_id == source.organization_id,
            DocumentVersion.document_id == doc.id,
            DocumentVersion.number == doc.latest_number,
            DocumentVersion.status == "ready",
        )
    )
    if version is None:
        return doc.title, []
    rows = db.execute(
        select(DocumentText.source_kind, DocumentText.source_number, DocumentText.content)
        .where(
            DocumentText.organization_id == doc.organization_id,
            DocumentText.document_id == doc.id,
            DocumentText.version_id == version,
        )
        .order_by(DocumentText.position)
    )
    return doc.title, [(f"{kind.capitalize()} {number}", content) for kind, number, content in rows]


def load(engine, source):
    if source.deleted:
        return "", []
    with Session(engine) as db:
        bind(db, source)
        match source.source_type:
            case "document":
                return document(db, source)
            case "project":
                row = get(db, Project, source.source_id, source)
                if row:
                    return row.name, [("Project description", row.description)]
            case "task" | "comment":
                parent = get(db, Task, source.access_resource, source)
                if parent and not parent.deleted_at and parent.project_id == source.project_id:
                    if source.source_type == "task":
                        return parent.title, [("Task description", parent.description)]
                    row = get(db, TaskComment, source.source_id, source)
                    if row and row.task_id == parent.id and row.project_id == source.project_id:
                        return "Task comment", [("Comment text", row.body)]
            case "message":
                channel = get(db, Channel, source.access_resource, source)
                row = get(db, Message, source.source_id, source)
                if (
                    channel
                    and row
                    and channel.kind != "direct"
                    and not row.deleted_at
                    and row.channel_id == channel.id
                    and channel.project_id == source.project_id
                ):
                    return channel.name, [("Channel message", row.body)]
            case "meeting":
                row = get(db, Meeting, source.source_id, source)
                transcript = db.get(MeetingTranscript, (source.organization_id, source.source_id))
                if row and transcript:
                    return row.title, [
                        (meeting_location(segment.get("start_ms"), index), segment["text"])
                        for index, segment in enumerate(transcript.segments, 1)
                    ]
    return "", []


def meeting_location(ms, segment):
    if ms is None:
        return f"Segment {segment}"
    seconds = ms // 1000
    return f"{seconds // 60}:{seconds % 60:02d} (segment {segment})"


def complete(engine, claim, space, label, chunks, vectors, failure):
    with Session(engine) as db, db.begin():
        bind(db, claim)
        row = db.get(RagSource, claim.key, with_for_update=True)
        if not row or row.lease != claim.lease or row.revision != claim.revision:
            return
        row.lease = None
        if failure:
            row.state = "failed" if row.attempts >= MAX_ATTEMPTS else "pending"
            row.available_at = utcnow() + timedelta(seconds=2**row.attempts)
            logger.warning(
                "rag_indexing_failed", extra={"code": failure.code, "attempt": row.attempts}
            )
            return
        db.execute(
            delete(RagChunk).where(
                RagChunk.organization_id == row.organization_id,
                RagChunk.source_type == row.source_type,
                RagChunk.source_id == row.source_id,
            )
        )
        for index, (location, content) in enumerate(chunks):
            db.add(
                RagChunk(
                    organization_id=row.organization_id,
                    project_id=row.project_id,
                    source_type=row.source_type,
                    source_id=row.source_id,
                    access_resource=row.access_resource,
                    source_version=row.revision,
                    ordinal=index,
                    label=label[:180],
                    locator=location[:100],
                    content=content,
                    space=space,
                    embedding=cast(literal(vectors[index]), Vector()) if vectors else None,
                )
            )
        row.state = "ready"
        row.indexed_revision = row.revision


def process_one(engine, settings, embedder=None):
    space = rag.space(settings)
    claim = claim_next(engine, space)
    if claim is None:
        return False
    label, parts = load(engine, claim)
    chunks = list(rag.chunk_parts(parts))
    vectors = []
    failure = None
    try:
        if space != rag.KEYWORD_SPACE and chunks:
            embedder = embedder or rag.Embeddings(settings)
            for offset in range(0, len(chunks), BATCH_SIZE):
                batch = [f"{label}\n{value}" for _, value in chunks[offset : offset + BATCH_SIZE]]
                values = embedder.embed(batch)
                if len(values) != len(batch):
                    raise ProviderError("rag_embedding_invalid")
                vectors.extend(rag.literal(value) for value in values)
    except ProviderError as error:
        failure = error
    complete(engine, claim, space, label, chunks, vectors, failure)
    return True
