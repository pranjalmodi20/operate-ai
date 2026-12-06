from datetime import timedelta
from hashlib import sha256
from uuid import UUID, uuid4

from sqlalchemy import and_, exists, or_, select, text
from sqlalchemy.orm import Session

from app.domain import organizations, projects
from app.domain.identity import IdentityError
from app.persistence.documents import (
    Document,
    DocumentEvent,
    DocumentGrant,
    DocumentJob,
    DocumentVersion,
)
from app.persistence.identity import utcnow
from app.persistence.projects import Project


def keys(doc: Document):
    return {"organization_id": doc.organization_id, "document_id": doc.id}


def match(model, doc: Document):
    return (model.organization_id == doc.organization_id, model.document_id == doc.id)


def visibility(scope: organizations.Scope):
    actor = scope.membership
    project = select(Project.id).where(
        Project.id == Document.project_id, projects.visibility(scope)
    )
    grant = select(DocumentGrant.membership_id).where(
        DocumentGrant.organization_id == Document.organization_id,
        DocumentGrant.document_id == Document.id,
        DocumentGrant.membership_id == actor.id,
    )
    return and_(
        Document.organization_id == scope.organization.id,
        Document.deleted_at.is_(None),
        or_(Document.project_id.is_(None), exists(project)),
        or_(Document.restricted.is_(False), Document.creator_id == actor.user_id, exists(grant)),
    )


def bind(db: Session, document: UUID, *, writable: bool = False):
    db.execute(
        text(
            "SELECT set_config('operate.document_id', :document, true), "
            "set_config('operate.document_write', :write, true)"
        ),
        {"document": str(document), "write": "yes" if writable else ""},
    )


def get(db, scope, id, *, write=False):
    query = select(Document).where(Document.id == id, visibility(scope))
    doc = db.scalar(query)
    if doc is None:
        raise organizations.missing()
    project = projects.authorize(db, scope, doc.project_id) if doc.project_id else None
    manageable = doc.creator_id == scope.membership.user_id or (
        project.access in ("owner", "editor")
        if project
        else scope.membership.role in ("owner", "manager")
    )
    if project:
        manageable &= project.access in ("owner", "editor") and project.project.archived_at is None
    if write and not manageable:
        raise organizations.denied()
    bind(db, doc.id, writable=write)
    if write:
        # Document workers use this same row lock before extraction or storage cleanup.
        db.scalar(query.with_for_update())
    return doc, manageable


def event(db, doc, kind, version=None):
    db.add(DocumentEvent(**keys(doc), kind=kind, version_id=version))


def append_version(db, doc, actor, filename, kind, data):
    doc.latest_number += 1
    doc.updated_at = utcnow()
    version = DocumentVersion(
        **keys(doc),
        id=uuid4(),
        number=doc.latest_number,
        creator_id=actor.id,
        filename=filename,
        kind=kind,
        size=len(data),
        checksum=sha256(data).hexdigest(),
        status="uploading",
    )
    db.add(version)
    db.flush()
    db.add(
        DocumentJob(
            **keys(doc),
            version_id=version.id,
            kind="extract",
            state="staging",
            available_at=utcnow() + timedelta(minutes=5),
        )
    )
    return version


def create(db, scope, actor, filename, kind, data, project_id, restricted):
    if project_id:
        projects.authorize(db, scope, project_id).require("owner", "editor")
    doc = Document(
        id=uuid4(),
        organization_id=scope.organization.id,
        project_id=project_id,
        creator_id=actor.id,
        title=filename,
        restricted=restricted,
        latest_number=0,
    )
    bind(db, doc.id, writable=True)
    db.add(doc)
    db.flush()
    return doc, append_version(db, doc, actor, filename, kind, data)


def version_get(db, doc, id):
    row = db.scalar(
        select(DocumentVersion).where(*match(DocumentVersion, doc), DocumentVersion.id == id)
    )
    if row is None:
        raise organizations.missing()
    return row


def finalize(db, doc, version):
    job = db.scalar(
        select(DocumentJob).where(
            *match(DocumentJob, doc),
            DocumentJob.version_id == version.id,
            DocumentJob.kind == "extract",
        )
    )
    if job is None or job.state != "staging":
        raise IdentityError(409, "document_upload_interrupted", "This upload expired. Try again.")
    job.state = "queued"
    job.available_at = utcnow()
    version.status = "queued"
    version.uploaded_at = utcnow()
    event(db, doc, "version_uploaded", version.id)


def delete(db, scope, doc):
    versions = db.scalars(select(DocumentVersion).where(*match(DocumentVersion, doc)))
    for version in versions:
        db.add(DocumentJob(**keys(doc), version_id=version.id, kind="purge", state="queued"))
    event(db, doc, "document_deleted")
    organizations.audit(
        db, doc.organization_id, scope.membership.user_id, "document.deleted", doc.id
    )
    # Flush while the old row is still visible to child insert policies.
    db.flush()
    doc.deleted_at = utcnow()


def set_grant(db, scope, doc, membership_id, allowed):
    if not doc.restricted:
        raise IdentityError(422, "document_open_access", "Only restricted documents use grants.")
    member, _ = organizations.member_in_scope(db, doc.organization_id, membership_id)
    if allowed and doc.project_id and member.role != "owner":
        project = projects.authorize(db, scope, doc.project_id)
        if (
            project.project.owner_membership_id != member.id
            and projects.member_entry(db, project.project, member.id) is None
        ):
            raise organizations.missing()
    key = (doc.organization_id, doc.id, member.id)
    grant = db.get(DocumentGrant, key)
    if allowed and grant is None:
        db.add(DocumentGrant(**keys(doc), membership_id=member.id))
    elif not allowed and grant is not None:
        db.delete(grant)
    else:
        return
    event(db, doc, "permissions_updated")
    action = "document.access_granted" if allowed else "document.access_revoked"
    organizations.audit(db, doc.organization_id, scope.membership.user_id, action, doc.id)


def list_documents(db, scope, q, project_id, kind, status, cursor, limit):
    rows = (
        select(Document, DocumentVersion)
        .join(
            DocumentVersion,
            and_(
                *match(DocumentVersion, Document), DocumentVersion.number == Document.latest_number
            ),
        )
        .where(visibility(scope))
        .order_by(Document.id)
    )
    if q:
        rows = rows.where(
            or_(
                Document.title.icontains(q, autoescape=True),
                DocumentVersion.filename.icontains(q, autoescape=True),
            )
        )
    if project_id == "workspace":
        rows = rows.where(Document.project_id.is_(None))
    elif project_id is not None:
        projects.authorize(db, scope, project_id)
        rows = rows.where(Document.project_id == project_id)
    if kind:
        rows = rows.where(DocumentVersion.kind == kind)
    if status:
        rows = rows.where(DocumentVersion.status == status)
    if cursor:
        rows = rows.where(Document.id > cursor)
    page = db.execute(rows.limit(limit + 1)).all()
    return page[:limit], page[limit - 1][0].id if len(page) > limit else None
