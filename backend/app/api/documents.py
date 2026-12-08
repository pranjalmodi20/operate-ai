import zipfile
import zlib
from hashlib import sha256
from typing import Annotated, Literal
from urllib.parse import quote
from uuid import UUID
from xml.etree.ElementTree import ParseError

from defusedxml.common import DefusedXmlException
from fastapi import APIRouter, Depends, Query, Request, Response
from sqlalchemy import select

from app.api.auth import Database, Input, csrf_protected
from app.api.organizations import Actor, ReadScope, WriteScope
from app.domain import document_extract, documents, organizations, projects
from app.domain.identity import IdentityError
from app.persistence.document_storage import Store, get_store
from app.persistence.documents import DocumentGrant, DocumentText, DocumentVersion

router = APIRouter(prefix="/api/v1/workspaces/{workspace_id}/documents", tags=["Documents"])
item = "/{document_id}"
version_path = item + "/versions/{version_id}"
Kind = Literal["pdf", "docx", "txt", "md"]
Status = Literal["uploading", "queued", "ready", "failed"]
Filename = Annotated[str, Query(min_length=1, max_length=180)]
Limit = Annotated[int, Query(ge=1, le=100)]


class GrantInput(Input):
    allowed: bool


def storage(request: Request):
    try:
        return get_store(request.app.state.settings)
    except Exception:
        raise unavailable() from None


Storage = Annotated[Store, Depends(storage)]


def unavailable():
    return IdentityError(503, "document_storage_unavailable", "Document storage is unavailable.")


async def payload(request: Request) -> bytes:
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > document_extract.MAX_BYTES:
            raise IdentityError(413, "document_file_size", "Documents can be up to 10 MiB.")
        data.extend(chunk)
    if not data:
        raise IdentityError(422, "document_empty", "Choose a non-empty document.")
    return bytes(data)


def require_new_document(db: Database, scope: ReadScope, project_id: UUID | None = None):
    if project_id:
        projects.authorize(db, scope, project_id).require("owner", "editor")


def require_document_version(document_id: UUID, db: Database, scope: ReadScope):
    _, manageable = documents.get(db, scope, document_id)
    if not manageable:
        raise organizations.denied()


async def new_document_payload(request: Request, _: Annotated[None, Depends(require_new_document)]):
    return await payload(request)


async def version_payload(request: Request, _: Annotated[None, Depends(require_document_version)]):
    return await payload(request)


NewDocumentContent = Annotated[bytes, Depends(new_document_payload)]
VersionContent = Annotated[bytes, Depends(version_payload)]


def validated(filename, data):
    try:
        return document_extract.validate(filename, data)
    except (
        ValueError,
        ParseError,
        KeyError,
        zipfile.BadZipFile,
        DefusedXmlException,
        OSError,
        zlib.error,
    ):
        raise IdentityError(
            422, "document_file_invalid", "Choose a valid PDF, DOCX, UTF-8 TXT, or Markdown file."
        ) from None


def version_view(row):
    return {
        "id": row.id,
        "number": row.number,
        "filename": row.filename,
        "kind": row.kind,
        "size": row.size,
        "status": row.status,
        "created_at": row.created_at,
        "downloadable": row.uploaded_at is not None,
        "error_code": row.error_code,
    }


def view(doc):
    return {
        "id": doc.id,
        "title": doc.title,
        "project_id": doc.project_id,
        "restricted": doc.restricted,
        "updated_at": doc.updated_at,
    }


def finalize_upload(db, actor, doc, version, store, data):
    workspace_id, doc_id, version_id = doc.organization_id, doc.id, version.id
    db.commit()  # Keep the reservation even if object storage or the API process fails.
    organizations.identify(db, actor)
    scope = organizations.authorize(db, actor, workspace_id, write=True)
    doc, _ = documents.get(db, scope, doc_id, write=True)
    version = documents.version_get(db, doc, version_id)
    documents.finalize(db, doc, version)
    organizations.audit(db, doc.organization_id, actor.id, "document.version_uploaded", doc.id)
    try:
        store.put(version.key, data)
    except Exception:
        raise unavailable() from None
    result = view(doc) | {"latest": version_view(version)}
    db.commit()
    return result


@router.post("", status_code=201, dependencies=csrf_protected)
def create_document(
    filename: Filename,
    data: NewDocumentContent,
    db: Database,
    actor: Actor,
    scope: ReadScope,
    store: Storage,
    project_id: UUID | None = None,
    restricted: bool = False,
):
    name, kind = validated(filename, data)
    scope = organizations.authorize(db, actor, scope.organization.id, write=True)
    doc, version = documents.create(db, scope, actor, name, kind, data, project_id, restricted)
    return finalize_upload(db, actor, doc, version, store, data)


@router.post(item + "/versions", status_code=201, dependencies=csrf_protected)
def upload_version(
    document_id: UUID,
    filename: Filename,
    data: VersionContent,
    db: Database,
    actor: Actor,
    scope: ReadScope,
    store: Storage,
):
    name, kind = validated(filename, data)
    scope = organizations.authorize(db, actor, scope.organization.id, write=True)
    doc, _ = documents.get(db, scope, document_id, write=True)
    version = documents.append_version(db, doc, actor, name, kind, data)
    return finalize_upload(db, actor, doc, version, store, data)


@router.get("")
def list_documents(
    db: Database,
    scope: ReadScope,
    q: Annotated[str, Query(max_length=120)] = "",
    collection: UUID | Literal["workspace"] | None = None,
    kind: Kind | None = None,
    status: Status | None = None,
    cursor: UUID | None = None,
    limit: Limit = 30,
):
    if "\x00" in q:
        raise IdentityError(422, "document_invalid_search", "Enter a valid search term.")
    rows, next_cursor = documents.list_documents(
        db,
        scope,
        q.strip(),
        collection,
        kind,
        status,
        cursor,
        limit,
    )
    return {
        "items": [view(doc) | {"latest": version_view(latest)} for doc, latest in rows],
        "next_cursor": next_cursor,
    }


@router.get(item)
def details(
    document_id: UUID,
    db: Database,
    scope: ReadScope,
    before: Annotated[int | None, Query(ge=1)] = None,
    limit: Limit = 30,
):
    doc, manageable = documents.get(db, scope, document_id)
    query = select(DocumentVersion).where(*documents.match(DocumentVersion, doc))
    if before is not None:
        query = query.where(DocumentVersion.number < before)
    rows = list(db.scalars(query.order_by(DocumentVersion.number.desc()).limit(limit + 1)))
    return view(doc) | {
        "manageable": manageable,
        "versions": [version_view(row) for row in rows[:limit]],
        "next_before": rows[limit - 1].number if len(rows) > limit else None,
    }


@router.get(version_path + "/download")
def download(document_id: UUID, version_id: UUID, db: Database, scope: ReadScope, store: Storage):
    doc, _ = documents.get(db, scope, document_id)
    version = documents.version_get(db, doc, version_id)
    if version.uploaded_at is None:
        raise organizations.missing()
    try:
        data = store.get(version.key)
    except Exception:
        raise unavailable() from None
    if len(data) != version.size or sha256(data).hexdigest() != version.checksum:
        raise unavailable()
    return Response(
        data,
        media_type="application/octet-stream",
        headers={
            "Content-Disposition": "attachment; filename*=UTF-8''" + quote(version.filename),
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "sandbox",
        },
    )


@router.get(version_path + "/preview")
def preview(document_id: UUID, version_id: UUID, db: Database, scope: ReadScope):
    doc, _ = documents.get(db, scope, document_id)
    version = documents.version_get(db, doc, version_id)
    if version.status != "ready":
        raise IdentityError(409, "document_preview_unavailable", "The text preview is unavailable.")
    rows = list(
        db.scalars(
            select(DocumentText)
            .where(
                *documents.match(DocumentText, doc),
                DocumentText.version_id == version_id,
            )
            .order_by(DocumentText.position)
            .limit(41)
        )
    )
    return {
        "sources": [
            {"kind": row.source_kind, "number": row.source_number, "text": row.content[:2000]}
            for row in rows[:40]
        ],
        "truncated": len(rows) > 40 or any(len(row.content) > 2000 for row in rows),
    }


@router.get(item + "/permissions")
def permissions(document_id: UUID, db: Database, scope: ReadScope):
    doc, manageable = documents.get(db, scope, document_id)
    if not manageable:
        raise organizations.denied()
    # The scoped policy also makes grants to other members available to managers of this document.
    documents.bind(db, doc.id, writable=True)
    return list(
        db.scalars(select(DocumentGrant.membership_id).where(*documents.match(DocumentGrant, doc)))
    )


@router.patch(item + "/permissions/{membership_id}", status_code=204, dependencies=csrf_protected)
def grant(
    document_id: UUID, membership_id: UUID, data: GrantInput, db: Database, scope: WriteScope
):
    doc, _ = documents.get(db, scope, document_id, write=True)
    documents.set_grant(db, scope, doc, membership_id, data.allowed)
    db.commit()


@router.delete(item, status_code=204, dependencies=csrf_protected)
def delete_document(document_id: UUID, db: Database, scope: WriteScope):
    doc, _ = documents.get(db, scope, document_id, write=True)
    documents.delete(db, scope, doc)
    db.commit()
