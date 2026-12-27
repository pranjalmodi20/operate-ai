import hashlib
import hmac
import json
from base64 import urlsafe_b64encode
from datetime import timedelta
from urllib.parse import parse_qs, urlsplit
from uuid import UUID, uuid4

import pytest
from pydantic import SecretStr, ValidationError
from sqlalchemy import func, select, text, update
from sqlalchemy.orm import Session
from test_agents import launch, route_path
from test_agents import restricted_control as restricted_control
from test_approvals import review_setup as review_setup
from test_workspaces import BASE, write
from test_workspaces import actors as actors
from test_workspaces import runtime_database as runtime_database

from app.domain import integrations
from app.integrations import credentials, read_only
from app.integrations.github import (
    PERMISSIONS,
    GitHub,
    Installation,
    PullRequest,
    Repository,
    TokenSet,
    Unavailable,
    verify_signature,
)
from app.persistence.identity import utcnow
from app.persistence.integrations import Connection, ExternalItem, Source, WebhookReceipt
from app.workers import agents
from app.workers import integrations as worker

CALLBACK = "/api/v1/integrations/github/callback"
WEBHOOK = "/api/v1/integrations/github/webhook"
TOKEN = "mocked-provider-token-" + "a" * 25
REFRESH = "mocked-refresh-token-" + "b" * 25
SECRET = "mocked-webhook-fixture"


@pytest.mark.parametrize("provider", ("google_drive", "google_calendar", "slack"))
def test_read_only_connectors_bind_access_to_the_connecting_user(
    review_setup, monkeypatch, provider
):
    owner, manager, _, outsider, org, _, _, _, _, admin, _ = review_setup
    settings, _ = config(owner, monkeypatch)
    callback_path = f"/api/v1/integrations/{provider}/callback"
    platform = "slack" if provider == "slack" else "google"
    settings = settings.model_copy(
        update={
            f"{platform}_client_id": "fixture-client",
            f"{platform}_client_secret": SecretStr("fixture-client-secret"),
            f"{provider}_callback_url": "https://fixture.invalid" + callback_path,
        }
    )
    owner.app.state.settings = settings
    revoked = False
    exchanges = []

    def response(url, **kwargs):
        nonlocal revoked
        if url.endswith(("/token", "/oauth.v2.access")):
            form = kwargs["form"]
            exchanges.append(form["grant_type"])
            token = {
                "access_token": TOKEN,
                "expires_in": 5000,
                "token_type": "user" if provider == "slack" else "Bearer",
                "scope": ("," if provider == "slack" else " ").join(read_only.SCOPES[provider]),
            }
            if form["grant_type"] == "authorization_code" or provider == "slack":
                token["refresh_token"] = REFRESH
            if provider == "slack":
                return (
                    {"ok": True, "authed_user": token}
                    if form["grant_type"] == "authorization_code"
                    else {"ok": True, **token}
                )
            return token
        assert kwargs["token"] == TOKEN
        if url.endswith("/userinfo"):
            return {"sub": "123456789012345678901", "email": "fixture@example.com"}
        if url.endswith("/auth.test"):
            return {"ok": True, "team_id": "T1TEST", "user_id": "U1TEST", "team": "Fixture"}
        if revoked:
            raise Unavailable("reconnect_required")
        if url.endswith("/files"):
            return {
                "files": [{"id": "FILE1", "name": "Fixture file", "mimeType": "text/plain"}],
                "nextPageToken": "next",
            }
        if url.endswith("/calendarList"):
            return {
                "items": [{"id": "fixture@example.com", "summary": "Fixture calendar"}],
                "nextPageToken": "next",
            }
        if url.endswith("/conversations.list"):
            return {
                "ok": True,
                "channels": [{"id": "C1TEST", "name": "Fixture Slack"}],
                "response_metadata": {"next_cursor": "next"},
            }
        if url.endswith("/files/FILE1"):
            if kwargs.get("text"):
                return "Fixture file contents"
            return {"id": "FILE1", "name": "Fixture file", "mimeType": "text/plain"}
        if url.endswith("/calendars/fixture%40example.com/events"):
            return {"items": [{"id": "EVENT1", "summary": "Fixture event"}]}
        if url.endswith("/conversations.history"):
            assert kwargs["params"]["channel"] == "C1TEST"
            return {"ok": True, "messages": [{"ts": "1000000.000000", "text": "Fixture message"}]}
        pytest.fail("Unexpected provider endpoint")

    monkeypatch.setattr(read_only, "request_json", response)
    root = f"{BASE}/{org['id']}/integrations/{provider}"
    assert owner.post(root + "/authorize").status_code == 403
    start = write(owner, root + "/authorize")
    assert start.status_code == 200
    params = parse_qs(urlsplit(start.json()["authorize_url"]).query)
    if provider == "slack":
        assert "code_challenge_method" not in params
    else:
        assert params["code_challenge_method"] == ["S256"]
    granted = params["user_scope" if provider == "slack" else "scope"][0]
    assert set(granted.replace(",", " ").split()) == set(read_only.SCOPES[provider])
    callback = {"state": params["state"][0], "code": "fixture-code"}
    assert manager.get(callback_path, params=callback, follow_redirects=False).status_code == 400
    result = owner.get(callback_path, params=callback, follow_redirects=False)
    assert result.status_code == 303 and result.headers["location"].endswith("result=connected")
    assert owner.get(callback_path, params=callback, follow_redirects=False).status_code == 400
    preview = owner.get(root + "/preview")
    assert preview.status_code == 200 and preview.json()["next_cursor"] == "next"
    resource = preview.json()["items"][0]["id"]
    detail = owner.get(root + "/preview", params={"resource": resource})
    assert detail.status_code == 200 and detail.json()["items"]
    assert TOKEN not in preview.text and REFRESH not in preview.text
    assert manager.get(root + "/preview").status_code == 403
    assert outsider.get(root + "/preview").status_code == 404
    assert owner.get(root + "/preview", params={"resource": ".."}).status_code == 422
    with admin.begin() as conn:
        row = conn.execute(
            select(Connection.credentials).where(
                Connection.provider == provider, Connection.organization_id == UUID(org["id"])
            )
        ).one()
        assert TOKEN.encode() not in row.credentials and REFRESH.encode() not in row.credentials
        conn.execute(
            update(Connection)
            .where(Connection.provider == provider, Connection.organization_id == UUID(org["id"]))
            .values(expires_at=utcnow() - timedelta(seconds=1))
        )
    assert owner.get(root + "/preview").status_code == 200
    assert exchanges == ["authorization_code", "refresh_token"]
    revoked = True
    assert owner.get(root + "/preview").status_code == 403
    assert write(owner, root, method="DELETE").status_code == 204
    with admin.begin() as conn:
        assert (
            conn.execute(
                text(
                    "SELECT count(*) FROM organization_audit_events "
                    "WHERE organization_id = :org "
                    "AND action IN ('integration.connected', 'integration.disconnected')"
                ),
                {"org": UUID(org["id"])},
            ).scalar_one()
            == 2
        )


class Provider(GitHub):
    def __init__(self, settings):
        super().__init__(settings)
        self.repository_value = Repository(id=88, full_name="fixture/roadmap", private=True)
        self.page = [
            PullRequest(
                id=301,
                number=1,
                title="Inspect release notes as plain text",
                state="open",
                draft=True,
                updated_at=utcnow(),
            )
        ]
        self.tag = '"sample-etag-1"'
        self.block = None
        self.calls = []
        self.exchanges = 0
        self.rotations = 0

    def exchange(self, code, verifier):
        assert code == "fixture-oauth-code" and len(verifier) == 64
        self.exchanges += 1
        return TokenSet(
            access_token=TOKEN,
            refresh_token=REFRESH,
            expires_in=3600,
            token_type="bearer",
        )

    def refresh(self, secret):
        assert secret == REFRESH
        self.rotations += 1
        return self.exchange("fixture-oauth-code", "x" * 64)

    def account(self, token):
        assert token == TOKEN
        return 13, "fixture-account"

    def installations(self, token):
        assert token == TOKEN
        return iter([Installation(id=77, permissions=PERMISSIONS)])

    def repositories(self, token, installation):
        return iter([self.repository_value]) if installation == 77 else iter([])

    def pull_requests(self, token, repo, etag=None):
        self.calls.append(etag)
        if self.block:
            raise Unavailable(*self.block)
        return (None if etag == self.tag else self.page), self.tag


def config(owner, monkeypatch):
    settings = owner.app.state.settings.model_copy(
        update={
            "github_client_id": "fixture-github-app",
            "github_client_secret": SecretStr("fixture-oauth-secret"),
            "github_callback_url": "https://fixture.invalid" + CALLBACK,
            "github_webhook_secret": SecretStr(SECRET),
            "integration_encryption_key": SecretStr(urlsafe_b64encode(bytes(range(32))).decode()),
        }
    )
    owner.app.state.settings = settings
    fake = Provider(settings)
    monkeypatch.setattr(integrations, "client", lambda _: fake)
    return settings, fake


def authorize(owner, path):
    start = write(owner, path + "/github/authorize")
    assert start.status_code == 200, start.text
    query = parse_qs(urlsplit(start.json()["authorize_url"]).query)
    assert query["code_challenge_method"] == ["S256"]
    assert query["scope"] == ["offline_access"]
    return {"state": query["state"][0], "code": "fixture-oauth-code"}


def webhook(owner, delivery, payload, *, correct=True):
    body = json.dumps(payload).encode()
    signature = hmac.new(SECRET.encode(), body, hashlib.sha256).hexdigest()
    return owner.post(
        WEBHOOK,
        content=body,
        headers={
            "X-Hub-Signature-256": "sha256=" + (signature if correct else "0" * 64),
            "X-GitHub-Event": "pull_request",
            "X-GitHub-Delivery": str(delivery),
        },
    )


def test_permissions_crypto_and_invalid_signature():
    assert Installation(id=1, permissions=PERMISSIONS).readable
    assert not Installation(id=1, permissions=PERMISSIONS | {"issues": "write"}).readable
    assert not Installation(id=1, permissions={"metadata": "read"}).readable
    assert not verify_signature("fixture", b"data", "sha1=" + "0" * 40)
    with pytest.raises(ValidationError):
        Repository(id=1, full_name="account/..", private=True)
    with pytest.raises(ValidationError):
        Repository(id=1, full_name="https://fixture.invalid/foreign", private=True)


def test_oauth_mapping_webhook_sync_revocation_and_agent(
    review_setup,
    restricted_control,
    runtime_database,
    monkeypatch,
):
    owner, manager, member, outsider, org, foreign, project, _, _, admin, business = review_setup
    path = f"{BASE}/{org['id']}/integrations"
    assert owner.get(path).json()["providers"][0]["status"] == "unconfigured"
    assert write(owner, path + "/github/authorize").status_code == 503
    settings, fake = config(owner, monkeypatch)
    assert owner.post(path + "/github/authorize").status_code == 403
    assert owner.get(path).json()["providers"][0]["status"] == "disconnected"
    params = authorize(owner, path)
    assert manager.get(CALLBACK, params=params, follow_redirects=False).status_code == 400
    callback = owner.get(CALLBACK, params=params, follow_redirects=False)
    assert callback.status_code == 303 and callback.headers["location"].endswith("github=connected")
    assert owner.get(CALLBACK, params=params, follow_redirects=False).status_code == 400
    assert fake.exchanges == 1
    info = owner.get(path).json()
    assert (
        info["providers"][0]["scopes"] == PERMISSIONS
        and info["providers"][0]["status"] == "connected"
    )
    assert [item["status"] for item in info["providers"][1:]] == ["unconfigured"] * 3
    with Session(admin) as db:
        row = db.scalar(select(Connection).where(Connection.organization_id == UUID(org["id"])))
        assert TOKEN.encode() not in row.credentials and REFRESH.encode() not in row.credentials
        assert TOKEN in credentials.unseal(settings, integrations.context(row), row.credentials)
        with pytest.raises(Unavailable):
            credentials.unseal(settings, "wrong-workspace", row.credentials)

    with admin.begin() as db:
        db.execute(
            update(Connection)
            .where(Connection.organization_id == UUID(org["id"]))
            .values(expires_at=utcnow() - timedelta(seconds=1))
        )
        db.execute(
            text(
                "GRANT EXECUTE ON FUNCTION public.queue_github_delivery(uuid, bigint, bigint) "
                f"TO {runtime_database[2]}"
            )
        )
    repositories = owner.get(path + "/github/repositories")
    assert repositories.status_code == 200 and repositories.json()["items"][0]["id"] == 88
    assert fake.rotations == 1
    mapping = {"project_id": project["id"], "installation_id": 77, "repository_id": 88}
    assert (
        write(owner, path + "/github/mappings", mapping | {"repository_id": 89}).status_code == 403
    )
    assert (
        write(outsider, f"{BASE}/{foreign['id']}/integrations/github/mappings", mapping).status_code
        == 404
    )
    mapped = write(owner, path + "/github/mappings", mapping)
    assert mapped.status_code == 201, mapped.text
    mapped_id = mapped.json()["id"]
    url = f"{path}/projects/{project['id']}/github/{mapped_id}"
    first = owner.get(url)
    assert first.status_code == 200, first.text
    assert first.json()["pull_requests"][0]["number"] == 1
    assert manager.get(url).status_code == 404 and member.get(url).status_code == 404
    assert owner.get(url).status_code == 200 and fake.calls[-1] == fake.tag
    assert outsider.get(url).status_code == 404

    event = {"installation": {"id": 77}, "repository": {"id": 88}}
    delivery = uuid4()
    assert webhook(owner, delivery, event, correct=False).status_code == 403
    assert webhook(owner, delivery, event).status_code == 204
    assert webhook(owner, delivery, event).status_code == 204
    with Session(admin) as db:
        assert (
            db.scalar(
                select(func.count())
                .select_from(WebhookReceipt)
                .where(WebhookReceipt.id == delivery)
            )
            == 1
        )
    fake.page = []
    fake.tag = '"sample-etag-2"'
    assert worker.drain(admin, business, settings) == 1
    assert owner.get(url).json()["pull_requests"] == []
    with Session(admin) as db:
        assert (
            db.scalar(
                select(func.count())
                .select_from(ExternalItem)
                .where(ExternalItem.source_id == UUID(mapped_id))
            )
            == 0
        )

    base = f"{BASE}/{org['id']}/agents"
    assert (
        write(
            manager,
            base + "/runs",
            {
                "workflow": "knowledge",
                "project_id": project["id"],
                "github_source": mapped_id,
            },
        ).status_code
        == 404
    )
    run = launch(
        owner, base, workflow="knowledge", project_id=project["id"], github_source=mapped_id
    )
    for _ in range(10):
        agents.process_one(business, restricted_control, settings)
        approved_read = owner.get(route_path(base, run)).json()
        if approved_read["status"] == "completed":
            break
    assert approved_read["result"]["github"]["repository"] == "fixture/roadmap"

    fake.block = ("rate_limited", 180)
    limited = owner.get(url)
    assert limited.status_code == 429 and limited.headers["Retry-After"] == "180"
    calls = len(fake.calls)
    assert owner.get(url).status_code == 429 and len(fake.calls) == calls
    assert write(owner, url + "/sync").status_code == 202
    with admin.begin() as db:
        db.execute(update(Source).where(Source.id == UUID(mapped_id)).values(next_at=utcnow()))
    fake.block = ("access_revoked", 0)
    assert owner.get(url).status_code == 403
    unavailable = owner.get(route_path(base, run)).json()["result"]["github"]
    assert unavailable == {"unavailable": True}
    assert write(owner, path + "/github", method="DELETE").status_code == 204
    assert owner.get(path).json()["mappings"] == []
    assert owner.get(url).status_code == 404
