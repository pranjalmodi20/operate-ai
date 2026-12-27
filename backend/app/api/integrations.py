import json
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, Request, Response
from fastapi.responses import RedirectResponse
from sqlalchemy import delete, text

from app.api.auth import Database, Input, csrf_protected
from app.api.organizations import Actor, ReadScope, WriteScope
from app.core.logging import logger
from app.domain import integrations, organizations
from app.domain.identity import IdentityError
from app.integrations import credentials
from app.integrations.github import Id, Unavailable, verify_signature
from app.integrations.read_only import Connector, ProviderId
from app.persistence.identity import utcnow
from app.persistence.integrations import OAuthAttempt, Source

router = APIRouter(prefix="/api/v1", tags=["External integrations"])
root = "/workspaces/{workspace_id}/integrations"
base = "/integrations/github"
MAX_WEBHOOK = 2 * 1024 * 1024


class MappingInput(Input):
    project_id: UUID
    installation_id: Id
    repository_id: Id


def adapter(request):
    settings = request.app.state.settings
    return settings, integrations.client(settings)


@router.get(root)
def overview(db: Database, scope: ReadScope, request: Request):
    catalog = []
    for id, label in integrations.CATALOG:
        row = integrations.connection(db, scope, provider_id=id)
        try:
            if id == "github":
                adapter(request)
            else:
                read_only(request, id)
            status = row.status if row else "disconnected"
        except Unavailable:
            status = "unconfigured"
        catalog.append(
            {
                "provider": id,
                "label": label,
                "status": status,
                "account": row.account_label if row else None,
                "scopes": row.scopes if row else {},
                "can_disconnect": row is not None,
            }
        )
    return {
        "providers": catalog,
        "mappings": [
            mapping_view(item, project)
            for item, project in db.execute(
                integrations.source_rows(db, scope).order_by(Source.id).limit(100)
            )
        ],
    }


def mapping_view(row, project_name):
    return {
        "id": row.id,
        "project_id": row.project_id,
        "project_name": project_name,
        "status": row.status,
        "last_sync": row.synced_at,
    }


@router.post(root + "/github/authorize", dependencies=csrf_protected)
def authorize_github(db: Database, scope: WriteScope, request: Request):
    try:
        settings, provider = adapter(request)
        return {"authorize_url": integrations.start(db, scope, settings, provider)}
    except Unavailable as exc:
        raise integrations.error(exc) from None


@router.get(base + "/callback")
def callback(
    db: Database,
    actor: Actor,
    request: Request,
    state: Annotated[str, Query(pattern=r"^[A-Za-z0-9_-]{43}$")],
    code: Annotated[str | None, Query(min_length=1, max_length=500)] = None,
):
    try:
        settings, provider = adapter(request)
        org, verifier = integrations.consume(db, actor, state, settings)
    except Unavailable as exc:
        raise integrations.error(exc) from None
    path = f"{settings.frontend_origin}/workspaces/{org}/integrations"
    if not code:
        return RedirectResponse(path + "?github=denied", status_code=303)
    try:
        organizations.identify(db, actor)
        scope = organizations.authorize(db, actor, org, write=True)
        integrations.connect(db, scope, settings, provider, code, verifier)
    except Unavailable as exc:
        return RedirectResponse(path + f"?github={exc.code}", status_code=303)
    logger.info(
        "github_integration_connected",
        extra={"organization_id": str(org), "actor_id": str(actor.id)},
    )
    return RedirectResponse(path + "?github=connected", status_code=303)


@router.delete(root + "/github", status_code=204, dependencies=csrf_protected)
def disconnect(db: Database, scope: WriteScope):
    remove_connection(db, scope, "github")


def remove_connection(db, scope, provider_id):
    row = integrations.connection(db, scope, provider_id=provider_id, lock=True)
    organization_id, user_id = integrations.actor_keys(scope)
    if row is not None:
        organizations.audit(db, organization_id, user_id, "integration.disconnected", row.id)
        db.delete(row)
    db.execute(
        delete(OAuthAttempt).where(
            OAuthAttempt.organization_id == organization_id,
            OAuthAttempt.user_id == user_id,
            OAuthAttempt.provider == provider_id,
        )
    )
    db.commit()
    if row is not None:
        logger.info(
            "external_integration_disconnected",
            extra={
                "organization_id": str(organization_id),
                "actor_id": str(user_id),
                "provider": provider_id,
            },
        )


def read_only(request, provider_id):
    settings = request.app.state.settings
    platform = "slack" if provider_id == "slack" else "google"
    id = getattr(settings, f"{platform}_client_id")
    secret = getattr(settings, f"{platform}_client_secret")
    callback_url = getattr(settings, f"{provider_id}_callback_url")
    if not id or not secret or not integrations.valid_callback(settings, callback_url, provider_id):
        raise Unavailable("integration_unconfigured")
    credentials.cipher(settings)
    return settings, Connector(provider_id, id, secret, callback_url)


def read_only_error(exc):
    if exc.code == "rate_limited":
        return IdentityError(
            429, exc.code, "The provider limited requests. Try again later.", exc.retry_after
        )
    if exc.code in {"reconnect_required", "access_revoked"}:
        return IdentityError(
            403, exc.code, "The provider did not authorize access to this content."
        )
    return IdentityError(
        503, exc.code, "The provider is unavailable. Check your connection and try again."
    )


@router.post(root + "/{provider_id}/authorize", dependencies=csrf_protected)
def authorize_read_only(provider_id: ProviderId, db: Database, scope: WriteScope, request: Request):
    try:
        settings, provider = read_only(request, provider_id)
        return {
            "authorize_url": integrations.start(
                db, scope, settings, provider, provider_id=provider_id
            )
        }
    except Unavailable as exc:
        raise read_only_error(exc) from None


@router.get("/integrations/{provider_id}/callback")
def callback_read_only(
    provider_id: ProviderId,
    db: Database,
    actor: Actor,
    request: Request,
    state: Annotated[str, Query(pattern=r"^[A-Za-z0-9_-]{43}$")],
    code: Annotated[str | None, Query(min_length=1, max_length=2000)] = None,
):
    try:
        settings, provider = read_only(request, provider_id)
        org, verifier = integrations.consume(db, actor, state, settings, provider_id=provider_id)
    except Unavailable as exc:
        raise read_only_error(exc) from None
    path = f"{settings.frontend_origin}/workspaces/{org}/integrations?provider={provider_id}"
    if not code:
        return RedirectResponse(path + "&result=denied", status_code=303)
    organizations.identify(db, actor)
    scope = organizations.authorize(db, actor, org, write=True)
    try:
        token = provider.exchange(code, verifier)
        account, label = provider.account(token.access_token)
        integrations.save_connection(
            db,
            scope,
            settings,
            provider_id,
            account,
            label,
            {permission: "read" for permission in provider.scopes},
            token,
        )
    except Unavailable as exc:
        return RedirectResponse(path + f"&result={exc.code}", status_code=303)
    logger.info(
        "external_integration_connected",
        extra={"organization_id": str(org), "actor_id": str(actor.id), "provider": provider_id},
    )
    return RedirectResponse(path + "&result=connected", status_code=303)


@router.delete(root + "/{provider_id}", status_code=204, dependencies=csrf_protected)
def disconnect_read_only(provider_id: ProviderId, db: Database, scope: WriteScope):
    remove_connection(db, scope, provider_id)


@router.get(root + "/{provider_id}/preview")
def preview_read_only(
    provider_id: ProviderId,
    db: Database,
    scope: ReadScope,
    request: Request,
    resource: Annotated[str | None, Query(min_length=1, max_length=500)] = None,
    cursor: Annotated[str | None, Query(min_length=1, max_length=2048)] = None,
):
    if resource and (resource in {".", ".."} or any(c in resource for c in "/\\\x00")):
        raise IdentityError(422, "invalid_resource", "Select a valid provider item.")
    row = integrations.connection(db, scope, provider_id=provider_id, lock=True)
    try:
        settings, provider = read_only(request, provider_id)
        token = integrations.token_for(row, settings, provider)
        output = provider.preview(token, resource, cursor)
    except Unavailable as exc:
        if row and exc.code == "reconnect_required":
            row.status = exc.code
        db.commit()
        raise read_only_error(exc) from None
    db.commit()
    return output


@router.get(root + "/github/repositories")
def repositories(db: Database, scope: ReadScope, request: Request):
    row = integrations.connection(db, scope, lock=True)
    try:
        settings, provider = adapter(request)
        access = integrations.token_for(row, settings, provider)
        output = []
        for installation in provider.installations(access):
            for repo in provider.repositories(access, installation.id):
                output.append(repo.model_dump() | {"installation_id": installation.id})
                if len(output) >= 500:
                    break
            if len(output) >= 500:
                break
        db.commit()
        return {"items": output}
    except Unavailable as exc:
        if row and exc.code == "reconnect_required":
            row.status = exc.code
        db.commit()
        raise integrations.error(exc) from None


@router.post(root + "/github/mappings", status_code=201, dependencies=csrf_protected)
def map_source(data: MappingInput, db: Database, scope: WriteScope, request: Request):
    try:
        settings, provider = adapter(request)
        id = integrations.attach(
            db, scope, settings, provider, data.project_id, data.installation_id, data.repository_id
        )
        db.commit()
        return {"id": id}
    except Unavailable as exc:
        db.commit()
        raise integrations.error(exc) from None


@router.delete(
    root + "/projects/{project_id}/github/{source_id}",
    status_code=204,
    dependencies=csrf_protected,
)
def remove_mapping(project_id: UUID, source_id: UUID, db: Database, scope: WriteScope):
    row = integrations.source(db, scope, project_id, source_id)
    db.delete(row)
    db.commit()


@router.post(
    root + "/projects/{project_id}/github/{source_id}/sync",
    status_code=202,
    dependencies=csrf_protected,
)
def queue_sync(project_id: UUID, source_id: UUID, db: Database, scope: WriteScope):
    row = integrations.source(db, scope, project_id, source_id)
    # Honor a provider backoff regardless of who asks for a retry.
    if row.status not in ("rate_limited", "provider_unavailable"):
        row.next_at = utcnow()
    db.commit()
    return {"status": "queued"}


@router.get(root + "/projects/{project_id}/github/{source_id}")
def pull_requests(
    project_id: UUID, source_id: UUID, db: Database, scope: ReadScope, request: Request
):
    try:
        settings, provider = adapter(request)
        return integrations.authorized_items(db, scope, project_id, source_id, settings, provider)
    except Unavailable as exc:
        raise integrations.error(exc) from None


def webhook_id(value):
    if type(value) is not int or not 0 < value < 2**63:
        raise ValueError
    return value


@router.post(base + "/webhook", status_code=204)
async def webhook(request: Request, db: Database):
    secret = request.app.state.settings.github_webhook_secret
    if not secret:
        raise IdentityError(503, "webhook_unconfigured", "GitHub webhooks are unavailable.")
    buffer = bytearray()
    async for part in request.stream():
        if len(buffer) + len(part) > MAX_WEBHOOK:
            raise IdentityError(413, "webhook_too_large", "Webhook payload exceeds the limit.")
        buffer.extend(part)
    body = bytes(buffer)
    if not verify_signature(
        secret.get_secret_value(), body, request.headers.get("X-Hub-Signature-256", "")
    ):
        raise IdentityError(403, "webhook_invalid", "Webhook authentication failed.")
    event = request.headers.get("X-GitHub-Event")
    if event not in {"pull_request", "repository", "installation", "installation_repositories"}:
        return Response(status_code=204)
    try:
        delivery = UUID(request.headers["X-GitHub-Delivery"])
        payload = json.loads(body)
        installation = webhook_id(payload["installation"]["id"])
        repository = (
            webhook_id(payload["repository"]["id"])
            if event in {"pull_request", "repository"}
            else None
        )
    except (KeyError, TypeError, ValueError, RecursionError):
        raise IdentityError(400, "webhook_invalid", "Webhook payload is invalid.") from None
    db.execute(
        text("SELECT public.queue_github_delivery(:delivery, :installation, :repository)"),
        {
            "delivery": delivery,
            "installation": installation,
            "repository": repository,
        },
    )
    db.commit()
    return Response(status_code=204)
