import hashlib
from datetime import timedelta
from secrets import token_urlsafe
from urllib.parse import urlsplit
from uuid import uuid4

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert

from app.domain import organizations, projects
from app.domain.identity import IdentityError
from app.integrations import credentials
from app.integrations.github import PERMISSIONS, GitHub, TokenSet, Unavailable
from app.persistence.identity import utcnow
from app.persistence.integrations import Connection, ExternalItem, OAuthAttempt, Source

CATALOG = (
    ("github", "GitHub"),
    ("google_drive", "Google Drive"),
    ("google_calendar", "Google Calendar"),
    ("slack", "Slack"),
)


def valid_callback(settings, url, provider_id):
    try:
        callback = urlsplit(url or "")
    except ValueError:
        raise Unavailable("integration_unconfigured") from None
    valid_url = callback.scheme == "https" or (
        settings.app_env != "production"
        and callback.scheme == "http"
        and callback.hostname in ("localhost", "127.0.0.1")
    )
    return bool(
        valid_url
        and callback.hostname
        and not callback.username
        and not callback.password
        and not callback.query
        and not callback.fragment
        and callback.path == f"/api/v1/integrations/{provider_id}/callback"
    )


def client(settings):
    if not (
        valid_callback(settings, settings.github_callback_url, "github")
        and settings.github_client_id
        and settings.github_client_secret
    ):
        raise Unavailable("integration_unconfigured")
    credentials.cipher(settings)
    return GitHub(settings)


def error(exc):
    if exc.code in {"access_revoked", "reconnect_required"}:
        return IdentityError(403, exc.code, "GitHub access needs to be authorized again.")
    if exc.code == "rate_limited":
        return IdentityError(429, exc.code, "GitHub rate limited this connection.", exc.retry_after)
    return IdentityError(
        503, exc.code, "GitHub is unavailable. Check the connection and try again."
    )


def actor_keys(scope):
    return scope.organization.id, scope.membership.user_id


def connection(db, scope, *, provider_id="github", lock=False):
    org, actor = actor_keys(scope)
    query = select(Connection).where(
        Connection.organization_id == org,
        Connection.user_id == actor,
        Connection.provider == provider_id,
    )
    return db.scalar(query.with_for_update() if lock else query)


def source_rows(db, scope):
    org, actor = actor_keys(scope)
    return (
        select(Source, projects.Project.name)
        .join(
            projects.Project,
            (projects.Project.organization_id == org) & (projects.Project.id == Source.project_id),
        )
        .where(Source.organization_id == org, Source.user_id == actor, projects.visibility(scope))
    )


def source(db, scope, project, source_id):
    row = db.scalar(
        source_rows(db, scope).where(Source.id == source_id, Source.project_id == project)
    )
    if row is None:
        raise organizations.missing()
    return row


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def start(db, scope, settings, provider, *, provider_id="github"):
    org, actor = actor_keys(scope)
    now = utcnow()
    db.execute(
        delete(OAuthAttempt).where(
            OAuthAttempt.user_id == actor,
            OAuthAttempt.provider == provider_id,
            (OAuthAttempt.expires_at <= now) | (OAuthAttempt.organization_id == org),
        )
    )
    state, verifier = token_urlsafe(32), token_urlsafe(48)
    key = digest(state)
    db.add(
        OAuthAttempt(
            state_hash=key,
            organization_id=org,
            user_id=actor,
            provider=provider_id,
            verifier=credentials.seal(
                settings, f"{provider_id}:state:{key}:{org}:{actor}", verifier
            ),
            expires_at=now + timedelta(minutes=10),
        )
    )
    db.commit()
    return provider.authorization_url(state, verifier)


def consume(db, actor, state, settings, *, provider_id="github"):
    key = digest(state)
    attempt = db.execute(
        delete(OAuthAttempt)
        .where(
            OAuthAttempt.state_hash == key,
            OAuthAttempt.user_id == actor.id,
            OAuthAttempt.expires_at > utcnow(),
            OAuthAttempt.provider == provider_id,
        )
        .returning(OAuthAttempt.organization_id, OAuthAttempt.verifier)
    ).one_or_none()
    if attempt is None:
        raise IdentityError(400, "oauth_invalid_state", "Start a new authorization.")
    org, protected = attempt
    verifier = credentials.unseal(
        settings, f"{provider_id}:state:{key}:{org}:{actor.id}", protected
    )
    db.commit()
    return org, verifier


def context(row):
    return f"{row.provider}:credential:{row.organization_id}:{row.user_id}:{row.id}"


def store_tokens(row, token, settings):
    row.credentials = credentials.seal(settings, context(row), token.model_dump_json())
    row.expires_at = utcnow() + timedelta(seconds=token.expires_in)
    row.status = "connected"


def connect(db, scope, settings, provider, code, verifier):
    token = provider.exchange(code, verifier)
    id, label = provider.account(token.access_token)
    if not any(provider.installations(token.access_token)):
        raise Unavailable("installation_required")
    return save_connection(db, scope, settings, "github", str(id), label, PERMISSIONS, token)


def save_connection(db, scope, settings, provider_id, id, label, permissions, token):
    row = connection(db, scope, provider_id=provider_id, lock=True)
    org, actor = actor_keys(scope)
    if row and row.account_id != id:
        db.delete(row)
        db.flush()
        row = None
    if row is None:
        row = Connection(
            id=uuid4(), organization_id=org, user_id=actor, provider=provider_id, account_id=id
        )
        db.add(row)
    row.account_label = label
    row.scopes = permissions
    store_tokens(row, token, settings)
    organizations.audit(db, org, actor, "integration.connected", row.id)
    db.commit()


def token_for(row, settings, provider):
    if row is None or row.status != "connected":
        raise Unavailable("reconnect_required")
    token = TokenSet.model_validate_json(
        credentials.unseal(settings, context(row), row.credentials)
    )
    if row.expires_at <= utcnow() + timedelta(seconds=30):
        try:
            token = provider.refresh(token.refresh_token)
        except Unavailable as exc:
            if exc.code == "reconnect_required":
                row.status = "reconnect_required"
            raise
        store_tokens(row, token, settings)
    return token.access_token


def attach(db, scope, settings, provider, project_id, installation, external):
    project = projects.authorize(db, scope, project_id)
    project.require("owner", "editor")
    row = connection(db, scope, lock=True)
    access = token_for(row, settings, provider)
    repo = provider.repository(access, installation, external)
    source_id = db.scalar(
        insert(Source)
        .values(
            organization_id=row.organization_id,
            user_id=row.user_id,
            connection_id=row.id,
            project_id=project_id,
            installation_id=installation,
            external_id=repo.id,
            label=repo.full_name,
            status="pending",
        )
        .on_conflict_do_update(
            index_elements=["connection_id", "project_id", "external_id"],
            set_={
                "next_at": utcnow(),
                "attempts": 0,
                "installation_id": installation,
                "etag": None,
            },
        )
        .returning(Source.id)
    )
    return source_id


def item_query(row):
    return (
        ExternalItem.organization_id == row.organization_id,
        ExternalItem.user_id == row.user_id,
        ExternalItem.source_id == row.id,
    )


def sync(db, connection_row, row, settings, provider):
    now = utcnow()
    try:
        access = token_for(connection_row, settings, provider)
        repo = provider.repository(access, row.installation_id, row.external_id)
        records, tag = provider.pull_requests(access, repo, row.etag)
        if (records is None and not row.etag) or (
            records is not None and len({item.id for item in records}) != len(records)
        ):
            raise Unavailable("invalid_response")
    except Unavailable as exc:
        row.status = exc.code
        row.attempts = min(row.attempts + 1, 12)
        row.next_at = now + timedelta(seconds=max(exc.retry_after, min(3600, 30 * 2**row.attempts)))
        if exc.code in ("access_revoked", "reconnect_required"):
            db.execute(delete(ExternalItem).where(*item_query(row)))
            row.etag = None
            row.next_at = now + timedelta(hours=1)
            if exc.code == "reconnect_required" and connection_row is not None:
                connection_row.status = "reconnect_required"
        return exc
    if records is not None:
        ids = {item.id for item in records}
        db.execute(
            delete(ExternalItem).where(*item_query(row), ExternalItem.external_id.not_in(ids))
        )
        if records:
            statement = insert(ExternalItem).values(
                [
                    {
                        "organization_id": row.organization_id,
                        "user_id": row.user_id,
                        "source_id": row.id,
                        "external_id": item.id,
                        "updated_at": item.updated_at,
                        "payload": item.model_dump(mode="json", exclude={"updated_at", "id"}),
                    }
                    for item in records
                ]
            )
            db.execute(
                statement.on_conflict_do_update(
                    index_elements=["organization_id", "user_id", "source_id", "external_id"],
                    set_={
                        "updated_at": statement.excluded.updated_at,
                        "payload": statement.excluded.payload,
                    },
                    where=ExternalItem.updated_at <= statement.excluded.updated_at,
                )
            )
    row.label = repo.full_name
    row.etag = tag if tag and len(tag) <= 256 else None
    row.status, row.synced_at, row.attempts = "synced", now, 0
    row.next_at = now + timedelta(minutes=15)
    return None


def authorized_items(db, scope, project_id, source_id, settings, provider):
    projects.authorize(db, scope, project_id)
    row = source(db, scope, project_id, source_id)
    parent = connection(db, scope, lock=True)
    row = db.scalar(source_rows(db, scope).where(Source.id == row.id).with_for_update(of=Source))
    if row is None or parent is None or row.connection_id != parent.id:
        raise organizations.missing()
    if row.status in ("rate_limited", "provider_unavailable") and row.next_at > utcnow():
        wait = int((row.next_at - utcnow()).total_seconds())
        raise error(Unavailable(row.status, max(1, wait)))
    # Provider permissions and the current conditional representation are checked on every read.
    failure = sync(db, parent, row, settings, provider)
    if failure:
        db.commit()
        raise error(failure)
    items = db.scalars(
        select(ExternalItem)
        .where(*item_query(row))
        .order_by(ExternalItem.updated_at.desc(), ExternalItem.external_id)
    ).all()
    name, updated = row.label, row.synced_at
    result = [
        {
            **item.payload,
            "updated_at": item.updated_at,
            "url": f"https://github.com/{name}/pull/{int(item.payload['number'])}",
        }
        for item in items
    ]
    db.commit()
    return {"repository": name, "synced_at": updated, "pull_requests": result}


def summary(result):
    items = result["pull_requests"]
    return {
        "repository": result["repository"],
        "synced_at": result["synced_at"].isoformat(),
        "open": sum(item["state"] == "open" for item in items),
        "closed": sum(item["state"] == "closed" for item in items),
        "drafts": sum(item["state"] == "open" and item["draft"] for item in items),
    }
