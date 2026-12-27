import os
from datetime import timedelta
from secrets import token_urlsafe
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from psycopg.sql import SQL, Identifier, Literal
from pydantic import SecretStr
from sqlalchemy import event, text, update
from sqlalchemy.exc import IntegrityError, ProgrammingError
from sqlalchemy.orm import Session

from app.api import organizations as routes
from app.core.config import Settings
from app.domain import organizations
from app.domain.identity import digest, start_session
from app.main import create_app
from app.persistence.database import create_database_engine
from app.persistence.identity import User, utcnow
from app.persistence.organizations import Invitation

BASE = "/api/v1/workspaces"
INBOX = "/api/v1/workspace-invitations"
ORIGIN = "http://127.0.0.1:3000"


def create_test_login(conn, role):
    password = token_urlsafe(32)
    with conn.connection.driver_connection.cursor() as cursor:
        cursor.execute(
            SQL("CREATE ROLE {} LOGIN NOSUPERUSER NOBYPASSRLS PASSWORD {}").format(
                Identifier(role), Literal(password)
            )
        )
    return conn.engine.url.set(username=role, password=password).render_as_string(
        hide_password=False
    )


@pytest.fixture(scope="module")
def runtime_database():
    url = os.getenv("TEST_DATABASE_URL")
    if not url:
        pytest.skip("Set TEST_DATABASE_URL to a migrated, disposable PostgreSQL database.")
    admin = create_database_engine(url)
    role = f"workspace_test_{uuid4().hex}"
    with admin.begin() as conn:
        conn.execute(text(f"CREATE ROLE {role} NOLOGIN NOSUPERUSER NOBYPASSRLS"))
        conn.execute(text(f"GRANT USAGE ON SCHEMA public TO {role}"))
        conn.execute(
            text(f"GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO {role}")
        )
    try:
        yield url, admin, role
    finally:
        with admin.begin() as conn:
            conn.execute(text(f"DROP OWNED BY {role}"))
            conn.execute(text(f"DROP ROLE {role}"))
        admin.dispose()


@pytest.fixture
def actors(runtime_database, monkeypatch):
    url, admin, role = runtime_database
    deliveries = {}
    monkeypatch.setattr(
        routes,
        "deliver_workspace_invitation",
        lambda _settings, email, name, token: deliveries.update({(email, name): token}),
    )
    settings = Settings(_env_file=None, app_env="test", database_url=url)
    if redis_url := os.getenv("TEST_CHAT_REDIS_URL"):
        settings.redis_url = SecretStr(redis_url)
    app = create_app(settings)
    with TestClient(app) as lifespan_client:
        api_engine = app.state.database_engine

        @event.listens_for(api_engine, "connect")
        def assume_runtime_role(conn, _record):
            with conn.cursor() as cursor:
                cursor.execute(f"SET ROLE {role}")
            conn.commit()

        clients = {}
        accounts = {}
        for label in ("Alpha owner", "Beta owner", "Cross-workspace member", "New member", "Other"):
            email = f"workspace-{uuid4().hex}@example.com"
            with Session(admin, expire_on_commit=False) as db, db.begin():
                user = User(
                    name=label,
                    email=email,
                    password_hash="unused",
                    email_verified_at=None if label == "Other" else utcnow(),
                )
                db.add(user)
                db.flush()
                tokens = start_session(db, user, 600, 3600)
            client = TestClient(app, client=(f"workspace-test-{uuid4().hex}", 50000))
            # Each actor keeps its own cookies and peer address on the app's event loop.
            client.portal = lifespan_client.portal
            client.cookies.set("operate_access", tokens.access)
            client.cookies.set("operate_refresh", tokens.refresh)
            accounts[label] = user
            clients[label] = client
        try:
            yield clients, accounts, deliveries, admin, api_engine
        finally:
            for client in clients.values():
                client.close()


def write(client, path, body=None, method="POST"):
    csrf = client.get("/api/v1/auth/csrf", headers={"Origin": ORIGIN}).json()["csrf_token"]
    return client.request(
        method,
        path,
        json=body,
        headers={"Origin": ORIGIN, "X-CSRF-Token": csrf},
    )


def create(client, name):
    response = write(client, BASE, {"name": name})
    assert response.status_code == 201, response.json()
    return response.json()


def invite(client, workspace, email, role="member"):
    return write(client, f"{BASE}/{workspace['id']}/invitations", {"email": email, "role": role})


def accept(client, invitation):
    return write(client, f"{INBOX}/{invitation['id']}/decision", {"decision": "accept"})


def membership(client, org):
    return next(row["membership_id"] for row in client.get(BASE).json() if row["id"] == org["id"])


def test_independent_workspaces_isolate_direct_ids_search_queries_and_nested_resources(actors):
    clients, accounts, messages, admin, engine = actors
    alpha_owner, beta_owner, member = (
        clients["Alpha owner"],
        clients["Beta owner"],
        clients["Cross-workspace member"],
    )
    email = accounts["Cross-workspace member"].email
    alpha = create(alpha_owner, "Alpha")
    beta = create(beta_owner, "Beta")
    a, b = alpha["id"], beta["id"]
    assert alpha_owner.get(BASE).json() == [alpha]
    assert beta_owner.get(BASE).json() == [beta]
    assert member.get(BASE).json() == []

    for suffix in ("", "/settings", "/members", f"/members/{beta['membership_id']}"):
        assert alpha_owner.get(f"{BASE}/{b}{suffix}").status_code == 404
    assert beta_owner.get(f"{BASE}/{a}").status_code == 404
    assert alpha_owner.get(f"{BASE}/{a}/members/{beta['membership_id']}").status_code == 404
    assert alpha_owner.get(
        f"{BASE}/{a}/members",
        params={
            "q": "Beta owner",
            "organization_id": b,
        },
    ).json() == {"items": [], "next_cursor": None}
    assert alpha_owner.get(f"{BASE}/{a}/members", params={"q": "%"}).json()["items"] == []

    issued = invite(alpha_owner, alpha, email.upper())
    assert issued.status_code == 201
    invitation = issued.json()
    assert "token_digest" not in invitation and "token" not in invitation
    token = messages[(email, alpha["name"])]
    with Session(admin) as db:
        assert db.get(Invitation, UUID(invitation["id"])).token_digest == digest(token)
    assert beta_owner.get(INBOX).json() == []
    assert member.get(INBOX).json() == [invitation]
    assert accept(beta_owner, invitation).status_code == 404
    assert (
        write(beta_owner, f"{INBOX}/redeem", {"token": token, "decision": "accept"}).status_code
        == 404
    )
    assert (
        write(member, f"{INBOX}/redeem", {"token": token, "decision": "accept"}).status_code == 200
    )
    assert accept(member, invitation).status_code == 404

    second = invite(beta_owner, beta, email)
    assert second.status_code == 201
    assert accept(member, second.json()).status_code == 200
    assert {row["id"] for row in member.get(BASE).json()} == {a, b}
    assert member.get(f"{BASE}/{a}").status_code == member.get(f"{BASE}/{b}").status_code == 200
    a_member, b_member = membership(member, alpha), membership(member, beta)
    a_profile = f"{BASE}/{a}/members/{a_member}"
    b_profile = f"{BASE}/{b}/members/{b_member}"
    data = {"skills": ["Design"], "weekly_hours": 20}
    assert write(member, f"{a_profile}/profile", data, "PATCH").status_code == 200
    assert member.get(a_profile).json()["skills"] == ["Design"]
    assert member.get(b_profile).json()["weekly_hours"] is None
    assert write(member, f"{BASE}/{b}/members/{a_member}/profile", data, "PATCH").status_code == 404
    assert write(alpha_owner, f"{a_profile}/profile", data, "PATCH").status_code == 403

    actor = accounts["Alpha owner"]
    with Session(engine) as db:
        assert db.execute(text("SELECT count(*) FROM organizations")).scalar() == 0
        organizations.identify(db, actor)
        assert db.execute(text("SELECT name FROM organizations")).scalars().all() == ["Alpha"]
        organizations.set_scope(db, UUID(a))
        assert db.execute(text("SELECT count(*) FROM organization_settings")).scalar() == 1
        with pytest.raises(ProgrammingError), db.begin_nested():
            db.execute(text("UPDATE organization_settings SET organization_id=:b"), {"b": UUID(b)})
        with pytest.raises(IntegrityError), db.begin_nested():
            db.execute(
                text("INSERT INTO member_skills VALUES (:a, :member, 'Cross-tenant')"),
                {"a": UUID(a), "member": UUID(b_member)},
            )
        db.commit()
        assert db.execute(text("SELECT count(*) FROM organizations")).scalar() == 0


def test_role_hierarchy_and_immediate_revocation(actors):
    clients, accounts, _, _, _ = actors
    owner = clients["Alpha owner"]
    manager = clients["Cross-workspace member"]
    member = clients["New member"]
    org = create(owner, "Permissions")
    base = f"{BASE}/{org['id']}"
    invitation = invite(owner, org, accounts["Cross-workspace member"].email, "manager")
    assert invitation.status_code == 201
    assert accept(manager, invitation.json()).status_code == 200
    manager_id = membership(manager, org)
    assert invite(manager, org, accounts["New member"].email, "manager").status_code == 403
    regular = invite(manager, org, accounts["New member"].email)
    assert regular.status_code == 201
    assert accept(member, regular.json()).status_code == 200
    member_id = membership(member, org)
    assert invite(member, org, accounts["Other"].email).status_code == 403
    assert (
        write(manager, f"{base}/members/{member_id}", {"role": "manager"}, "PATCH").status_code
        == 403
    )
    assert write(member, f"{base}/members/{manager_id}", method="DELETE").status_code == 403
    for actor in (owner, manager):
        assert (
            write(actor, f"{base}/members/{org['membership_id']}", method="DELETE").status_code
            == 403
        )
    settings = {"name": "Renamed", "description": "Workspace description", "timezone": "UTC"}
    assert write(manager, f"{base}/settings", settings, "PATCH").status_code == 403
    assert write(owner, f"{base}/settings", settings, "PATCH").status_code == 200
    assert member.get(f"{base}/settings").json() == settings
    assert write(manager, f"{base}/members/{member_id}", method="DELETE").status_code == 204
    assert member.get(f"{base}/members").status_code == 404
    assert member.get(BASE).json() == []
    pending = invite(manager, {**org, "name": "Renamed"}, accounts["Other"].email)
    assert pending.status_code == 201
    assert (
        write(owner, f"{base}/members/{manager_id}", {"role": "member"}, "PATCH").status_code == 200
    )
    assert clients["Other"].get(INBOX).json() == []
    assert accept(clients["Other"], pending.json()).status_code == 404
    assert invite(manager, org, accounts["Other"].email).status_code == 403


def test_invitation_decline_expiry_and_duplicate_handling(actors):
    clients, accounts, _, admin, _ = actors
    owner, recipient = clients["Alpha owner"], clients["New member"]
    email = accounts["New member"].email
    org = create(owner, "Invitations")

    def try_invite():
        return invite(owner, org, email)

    first = try_invite()
    assert first.status_code == 201
    assert try_invite().json()["error"]["code"] == "invitation_pending"
    key = first.json()["id"]
    assert (
        write(recipient, f"{INBOX}/{key}/decision", {"decision": "decline"}).json()["status"]
        == "declined"
    )
    assert accept(recipient, first.json()).status_code == 404
    assert recipient.get(BASE).json() == []
    second = try_invite()
    assert second.status_code == 201
    with Session(admin) as db, db.begin():
        db.execute(
            update(Invitation)
            .where(Invitation.id == UUID(second.json()["id"]))
            .values(expires_at=utcnow() - timedelta(seconds=1))
        )
    assert accept(recipient, second.json()).status_code == 404
    assert recipient.get(INBOX).json() == []
    third = try_invite()
    assert third.status_code == 201
    assert accept(recipient, third.json()).status_code == 200
    assert try_invite().json()["error"]["code"] == "already_a_member"


def test_account_without_verified_email_must_use_the_addressed_invitation_token(actors):
    clients, accounts, deliveries, _, engine = actors
    owner, recipient, other = clients["Alpha owner"], clients["Other"], clients["Beta owner"]
    actor = accounts["Other"]
    org = create(owner, "Email-link workspace")
    invitation = invite(owner, org, actor.email).json()
    token = deliveries[(actor.email, org["name"])]
    assert recipient.get(INBOX).json() == []
    assert accept(recipient, invitation).status_code == 404
    assert (
        write(other, f"{INBOX}/redeem", {"token": token, "decision": "accept"}).status_code == 404
    )
    with Session(engine) as db:
        organizations.identify(db, actor)
        assert db.execute(text("SELECT count(*) FROM organization_invitations")).scalar() == 0
    assert (
        write(recipient, f"{INBOX}/redeem", {"token": token, "decision": "accept"}).status_code
        == 200
    )
    assert recipient.get(f"{BASE}/{org['id']}").status_code == 200
