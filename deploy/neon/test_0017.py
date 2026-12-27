"""Run against the archived 0017 backend. Every test rolls back its outer transaction."""

import os
from contextlib import ExitStack
from datetime import timedelta
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ProgrammingError, SQLAlchemyError
from sqlalchemy.orm import Session
from test_approvals import (  # noqa: F401
    decide,
    detail,
    review_setup,
    submission,
    submit,
)
from test_auth import (  # noqa: F401
    account,
    login,
    mutate,
    register,
    test_change_profile_password_and_limit_login,
    test_csrf_and_unauthorized_access,
    test_expired_access_refresh_and_refresh_replay,
    test_logout_revokes_tokens,
    test_registration_signs_in_without_email,
)
from test_chat import (  # noqa: F401
    channel,
    send,
    setup_chat,
    test_private_project_and_tenant_boundaries,
)
from test_documents import (  # noqa: F401
    library,
    test_document_permissions_project_scope_and_tenant_boundaries,
    test_invalid_files_and_missing_csrf,
)
from test_planning import (  # noqa: F401
    test_clarification_does_not_invent_data_or_invoke_provider,
    test_edits_and_independent_approval_create_everything_atomically,
    workspace_fixture,
)
from test_projects import (  # noqa: F401
    test_project_lifecycle_logs_and_milestone_constraints,
    test_project_ownership_transfer_and_workspace_revocation,
)
from test_projects import (
    test_project_visibility_permissions_and_scoped_queries as project_visibility,
)
from test_tasks import (  # noqa: F401
    make_task,
    task_collection,
    test_task_dependencies_and_project_authorization,
    test_task_subresources_are_scoped_and_attachments_are_private,
)
from test_workspaces import (  # noqa: F401
    BASE,
    INBOX,
    accept,
    create,
    invite,
    membership,
    test_account_without_verified_email_must_use_the_addressed_invitation_token,
    test_role_hierarchy_and_immediate_revocation,
    write,
)

from app import main
from app.api import organizations as routes
from app.core.config import Settings
from app.domain import identity, organizations
from app.domain.identity import start_session
from app.persistence.database import create_database_engine
from app.persistence.identity import User, utcnow

BRANCH = "br-gentle-moon-bi4x2ytc"
ENDPOINT = "ep-fragrant-fire-bih14x2j"
DATABASE = "operate_neon_compat"
CONTEXT_KEYS = (
    "chat_channel_id",
    "chat_manage",
    "rag_kind",
    "rag_project",
    "rag_resource",
    "rag_source",
    "actor_id",
    "actor_email",
    "actor_email_verified",
    "invitation_digest",
    "organization_id",
    "project_id",
    "project_access",
    "document_id",
    "document_write",
    "meeting_id",
    "meeting_edit",
)


@pytest.fixture(scope="session")
def runtime_engine():
    path = Path(os.environ["OPERATE_COMPAT_URL_FILE"])
    if path.stat().st_mode & 0o077:
        pytest.fail("The connection file must only be accessible by its owner.", pytrace=False)
    try:
        url = make_url(path.read_text().strip()).set(drivername="postgresql+psycopg")
        if url.username != "operate_api" or url.database != DATABASE:
            pytest.fail("Unexpected runtime login or database.", pytrace=False)
        if Path(url.query.get("host", "")).is_absolute():
            # An isolated local Unix socket is supported for rehearsals.
            expected_branch = None
        else:
            if (
                not url.host
                or not url.host.startswith(ENDPOINT + ".")
                or not url.host.endswith(".neon.tech")
                or set(url.query) - {"sslmode", "sslrootcert", "channel_binding"}
            ):
                pytest.fail("A direct Neon connection is required.", pytrace=False)
            expected_branch = BRANCH
            url = url.update_query_dict(
                {
                    "sslmode": "verify-full",
                    "sslrootcert": "system",
                    "channel_binding": "require",
                }
            )
        dsn = url.render_as_string(hide_password=False)
        engine = create_database_engine(dsn)
        with engine.connect() as db:
            identity = db.execute(
                text("""
                    SELECT session_user, current_user, current_database(),
                        current_setting('neon.branch_id', true),
                        r.rolsuper OR r.rolbypassrls OR r.rolcreaterole OR r.rolcreatedb
                            OR r.rolreplication,
                        EXISTS (SELECT FROM pg_auth_members WHERE member = r.oid),
                        EXISTS (SELECT FROM pg_class WHERE relowner = r.oid),
                        has_schema_privilege(current_user, 'public', 'CREATE')
                    FROM pg_roles r WHERE rolname = session_user
                """)
            ).one()
            if tuple(identity) != (
                "operate_api",
                "operate_api",
                DATABASE,
                expected_branch,
                False,
                False,
                False,
                False,
            ):
                pytest.fail(
                    "The runtime identity or target failed the safety checks.",
                    pytrace=False,
                )
    except (SQLAlchemyError, OSError, ValueError) as error:
        state = getattr(getattr(error, "orig", None), "sqlstate", None) or "unavailable"
        pytest.fail(
            f"Runtime connection check failed ({type(error).__name__}, {state}).",
            pytrace=False,
        )
    try:
        yield engine, dsn
    finally:
        engine.dispose()


@pytest.fixture(autouse=True)
def rollback_runtime(runtime_engine, monkeypatch):
    engine, dsn = runtime_engine
    monkeypatch.setenv("TEST_DATABASE_URL", dsn)
    with engine.connect() as conn, conn.begin() as outer:
        original_init = Session.__init__

        def join_outer(session, bind=None, **kwargs):
            if bind is conn:
                kwargs["join_transaction_mode"] = "create_savepoint"
            original_init(session, bind=bind, **kwargs)

        def clear_context(session, transaction, connection):
            if connection is conn and not transaction.nested:
                connection.execute(
                    text("""
                        SELECT set_config('operate.' || key, '', true)
                        FROM unnest(CAST(:keys AS text[])) AS key
                    """),
                    {"keys": list(CONTEXT_KEYS)},
                )

        monkeypatch.setattr(Session, "__init__", join_outer)
        monkeypatch.setattr(conn, "dispose", lambda: None, raising=False)
        monkeypatch.setattr(main, "create_database_engine", lambda _url: conn)
        event.listen(Session, "after_begin", clear_context)
        try:
            yield conn
            conn.execute(text("SET CONSTRAINTS ALL IMMEDIATE"))
        finally:
            event.remove(Session, "after_begin", clear_context)
            outer.rollback()


@pytest.fixture
def actors(rollback_runtime, monkeypatch, tmp_path):
    conn = rollback_runtime
    deliveries = {}

    def deliver(_settings, email, name, token):
        deliveries[email, name] = token

    monkeypatch.setattr(routes, "deliver_workspace_invitation", deliver)
    app = main.create_app(
        Settings(
            _env_file=None,
            app_env="test",
            database_url=os.environ["TEST_DATABASE_URL"],
            document_local_path=str(tmp_path / "documents"),
        )
    )
    clients, accounts = {}, {}
    with ExitStack() as stack:
        stack.enter_context(TestClient(app))
        for label in (
            "Alpha owner",
            "Beta owner",
            "Cross-workspace member",
            "New member",
            "Other",
        ):
            with Session(conn, expire_on_commit=False) as db, db.begin():
                user = User(
                    name=label,
                    email=f"compat-{uuid4().hex}@example.com",
                    password_hash="unused",
                    email_verified_at=None if label == "Other" else utcnow(),
                )
                db.add(user)
                db.flush()
                tokens = start_session(db, user, 600, 3600)
            client = TestClient(app, client=(f"compat-{uuid4().hex}", 50000))
            stack.callback(client.close)
            client.cookies.set("operate_access", tokens.access)
            client.cookies.set("operate_refresh", tokens.refresh)
            accounts[label], clients[label] = user, client
        yield clients, accounts, deliveries, conn, conn


def test_reviewer_executes_and_audit_is_append_only(review_setup):  # noqa: F811
    (
        owner,
        manager,
        member,
        outsider,
        org,
        _,
        project,
        project_url,
        accounts,
        _,
        conn,
    ) = review_setup
    approval = submit(owner, org, project_url, submission(project))
    assert outsider.get(approval).status_code == 404
    assert decide(owner, approval).status_code == 403
    assert decide(member, approval).status_code == 403
    assert decide(manager, approval).status_code == 200
    assert detail(owner, approval)["execution_status"] == "executed"
    with Session(conn) as db:
        organizations.identify(db, accounts["Alpha owner"])
        with (
            pytest.raises(ProgrammingError, match="permission denied"),
            db.begin_nested(),
        ):
            db.execute(text("DELETE FROM public.approval_audit_logs WHERE false"))


def test_assistant_meetings_monitoring_and_integration_status(actors):
    clients, _, _, _, _ = actors
    owner, outsider = clients["Alpha owner"], clients["Beta owner"]
    root = f"{BASE}/{create(owner, 'Compatibility APIs')['id']}"
    thread = write(owner, root + "/assistant/threads", {})
    assert thread.status_code == 201
    history = f"{root}/assistant/threads/{thread.json()['id']}"
    assert owner.get(history).status_code == 200
    assert outsider.get(history).status_code == 404
    meeting = write(owner, root + "/meetings", {"title": "Synthetic meeting"})
    assert meeting.status_code == 201
    assert outsider.get(f"{root}/meetings/{meeting.json()['id']}").status_code == 404
    assert owner.get(root + "/monitoring/notifications").status_code == 200
    assert owner.get(root + "/integrations").status_code == 200


def test_expired_refresh_token_cannot_renew_session(account, monkeypatch):  # noqa: F811
    client, _, email, _ = account
    assert register(client, email).status_code == 201
    later = utcnow() + timedelta(days=30)
    monkeypatch.setattr(identity, "utcnow", lambda: later)
    assert mutate(client, "refresh").status_code == 401


def test_reset_expiry_reuse_and_session_revocation(account, monkeypatch):  # noqa: F811
    client, _, email, deliveries = account
    assert register(client, email).status_code == 201
    assert mutate(client, "password-reset/request", {"email": email}).status_code == 202
    password = "Synthetic replacement password"
    body = {"token": deliveries[-1][1], "new_password": password}
    later = utcnow() + timedelta(hours=2)
    with monkeypatch.context() as clock:
        clock.setattr(identity, "utcnow", lambda: later)
        assert mutate(client, "password-reset/confirm", body).status_code == 400
    assert mutate(client, "password-reset/request", {"email": email}).status_code == 202
    body["token"] = deliveries[-1][1]
    assert mutate(client, "password-reset/confirm", body).status_code == 204
    assert mutate(client, "password-reset/confirm", body).status_code == 400
    assert client.get("/api/v1/auth/session").status_code == 401
    assert login(client, email, password).status_code == 200


def test_project_visibility_and_append_only_activity(actors):
    with pytest.raises(
        ProgrammingError, match="permission denied for table project_activity_logs"
    ) as denied:
        project_visibility(actors)
    assert denied.value.statement == "DELETE FROM project_activity_logs"


def test_task_lifecycle_and_append_only_activity(actors):
    clients, accounts, _, _, conn = actors
    owner, outsider = clients["Alpha owner"], clients["Beta owner"]
    workspace = create(owner, "Synthetic task lifecycle")
    collection = task_collection(owner, workspace)
    task = make_task(owner, collection, status="todo")
    intelligence = owner.get(collection.removesuffix("/tasks") + "/intelligence")
    assert intelligence.status_code == 200
    assert intelligence.json()["source"] == "live"
    assert intelligence.json()["refresh_pending"]
    item = f"{collection}/{task['id']}"
    assert outsider.get(item).status_code == 404
    done = write(owner, item + "/status", {"status": "done", "version": 1}, "PATCH")
    assert done.status_code == 200
    assert done.json()["completion_percentage"] == 100
    assert write(owner, item + "?version=1", method="DELETE").status_code == 409
    assert write(owner, item + "?version=2", method="DELETE").status_code == 204
    assert owner.get(item).status_code == 404
    with Session(conn) as db:
        organizations.identify(db, accounts["Alpha owner"])
        organizations.set_scope(db, UUID(workspace["id"]))
        assert (
            db.scalar(text("SELECT count(*) FROM task_activity WHERE action='task.deleted'")) == 1
        )
        with (
            pytest.raises(ProgrammingError, match="permission denied for table task_activity"),
            db.begin_nested(),
        ):
            db.execute(text("DELETE FROM public.task_activity WHERE false"))


def test_chat_message_reactions_and_durable_events(actors):
    owner, member, _, workspace, base, _, accounts, _, conn = setup_chat(actors)
    channel_id = channel(owner, base)
    path = f"{base}/channels/{channel_id}"
    messages = path + "/messages"
    message = send(owner, messages)
    path_message = f"{messages}/{message['id']}"
    assert (
        write(
            member,
            path_message + "/reaction",
            {"kind": "thanks", "enabled": True},
            "PATCH",
        ).status_code
        == 200
    )
    assert (
        write(member, path + "/read", {"sequence": message["sequence"]}, "PATCH").status_code == 200
    )
    assert (
        write(owner, path_message, {"body": "Synthetic edit", "version": 1}, "PATCH").status_code
        == 200
    )
    assert write(owner, path_message + "?version=2", method="DELETE").status_code == 200
    with Session(conn) as db:
        organizations.identify(db, accounts["Alpha owner"])
        organizations.set_scope(db, UUID(workspace["id"]))
        assert set(db.scalars(text("SELECT kind FROM public.chat_events"))) == {
            "channel.created",
            "message.created",
            "message.reaction",
            "channel.read",
            "message.edited",
            "message.deleted",
        }


def test_invitation_isolation_and_transaction_scope(actors):
    clients, accounts, deliveries, _, conn = actors
    owner, outsider, recipient = (
        clients[name] for name in ("Alpha owner", "Beta owner", "New member")
    )
    first = create(owner, "Compatibility workspace A")
    second = create(outsider, "Compatibility workspace B")
    assert owner.get(f"{BASE}/{second['id']}/members").status_code == 404
    email = accounts["New member"].email
    issued = invite(owner, first, email)
    assert issued.status_code == 201
    invitation = issued.json()
    assert "token_digest" not in invitation
    assert invite(owner, first, email).status_code == 409
    assert outsider.get(INBOX).json() == []
    assert accept(outsider, invitation).status_code == 404
    token = deliveries[email, first["name"]]
    assert (
        write(outsider, f"{INBOX}/redeem", {"token": token, "decision": "accept"}).status_code
        == 404
    )
    assert (
        write(recipient, f"{INBOX}/redeem", {"token": token, "decision": "accept"}).status_code
        == 200
    )
    assert accept(recipient, invitation).status_code == 404
    seat = membership(recipient, first)
    profile = f"{BASE}/{first['id']}/members/{seat}/profile"
    assert (
        write(recipient, profile, {"skills": ["Design"], "weekly_hours": 20}, "PATCH").status_code
        == 200
    )
    with Session(conn) as db:
        assert db.scalar(text("SELECT count(*) FROM public.organizations")) == 0
        organizations.identify(db, accounts["Alpha owner"])
        organizations.set_scope(db, UUID(first["id"]))
        assert db.scalars(text("SELECT id FROM public.organizations")).all() == [UUID(first["id"])]
        parameters = {"tenant": UUID(second["id"])}
        assert (
            db.scalar(
                text("SELECT count(*) FROM public.projects WHERE organization_id=:tenant"),
                parameters,
            )
            == 0
        )
        with pytest.raises(ProgrammingError), db.begin_nested():
            db.execute(
                text("UPDATE public.organization_settings SET organization_id=:tenant"),
                parameters,
            )
    with Session(conn) as db:
        assert db.scalar(text("SELECT count(*) FROM public.organizations")) == 0


@pytest.mark.parametrize("commit", [True, False], ids=["commit", "rollback"])
def test_transaction_context_clears_on_reused_backend(runtime_engine, commit):
    engine, _ = runtime_engine
    with engine.connect() as conn:
        transaction = conn.begin()
        backend = conn.scalar(text("SELECT pg_backend_pid()"))
        conn.scalar(
            text("SELECT set_config('operate.organization_id', :organization, true)"),
            {"organization": str(uuid4())},
        )
        if commit:
            transaction.commit()
        else:
            transaction.rollback()
        with conn.begin():
            assert conn.scalar(text("SELECT pg_backend_pid()")) == backend
            assert (
                conn.scalar(
                    text("SELECT NULLIF(current_setting('operate.organization_id', true), '')")
                )
                is None
            )
            assert conn.scalar(text("SELECT count(*) FROM public.projects")) == 0
