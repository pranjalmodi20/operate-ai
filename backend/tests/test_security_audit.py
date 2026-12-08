from uuid import UUID, uuid4

import pytest
from fastapi import Request
from fastapi.testclient import TestClient
from sqlalchemy import text, update
from test_approvals import review_setup as review_setup
from test_documents import library as library
from test_documents import upload
from test_health import app_for_test
from test_meetings import QUOTE
from test_meetings import create as create_meeting
from test_meetings import meeting_env as meeting_env
from test_projects import create_project
from test_workspaces import BASE, ORIGIN, write
from test_workspaces import actors as actors
from test_workspaces import runtime_database as runtime_database

from app.api import documents, request_limits
from app.persistence.database import UnsafeRuntimeRole, check_connection, create_database_engine
from app.persistence.meetings import MeetingJob


def test_json_limits_and_request_privacy_headers(monkeypatch):
    monkeypatch.setattr(request_limits, "JSON_LIMIT", 32)
    app = app_for_test()

    @app.post("/api/v1/size-check")
    def size_check(payload: dict):
        return {"accepted": len(payload["value"])}

    @app.post("/api/v1/stream-check")
    async def stream_check(request: Request):
        return {"received": len(await request.body())}

    def chunks():
        yield b'{"value":"'
        yield b"x" * 32
        yield b'"}'

    with TestClient(app) as client:
        assert client.post("/api/v1/size-check", json={"value": "small"}).json() == {"accepted": 5}
        oversized = client.post("/api/v1/size-check", json={"value": "x" * 32})
        streamed = client.post(
            "/api/v1/stream-check", headers={"Transfer-Encoding": "chunked"}, content=chunks()
        )
        streamed_json = client.post(
            "/api/v1/size-check",
            headers={"Content-Type": "application/json", "Transfer-Encoding": "chunked"},
            content=chunks(),
        )
    for response in (oversized, streamed, streamed_json):
        assert response.status_code == 413, response.text
        assert response.headers["Referrer-Policy"] == "no-referrer"
        assert response.headers["X-Frame-Options"] == "DENY"
        assert response.headers["X-Content-Type-Options"] == "nosniff"
        assert response.json()["error"]["request_id"] == response.headers["X-Request-ID"]


@pytest.mark.parametrize(
    ("path", "multiples"),
    [
        ("/api/v1/workspaces/workspace/documents", 10),
        ("/api/v1/workspaces/workspace/documents/document/versions", 10),
        ("/api/v1/workspaces/workspace/meetings/meeting/source", 10),
        ("/api/v1/workspaces/workspace/projects/project/tasks/task/attachments", 5),
        ("/api/v1/integrations/github/webhook", 2),
        ("/api/v1/auth/register", 1),
    ],
)
def test_body_limits_preserve_existing_binary_contracts(path, multiples):
    assert request_limits.limit_for({"path": path, "method": "POST"}) == multiples * 1024**2


def test_production_database_role_rejects_owner_and_allows_restricted_login(runtime_database):
    _, admin, _ = runtime_database
    role = f"audit_runtime_{uuid4().hex}"
    table = f"audit_rls_{uuid4().hex}"
    engine = create_database_engine(
        admin.url.set(username=role).render_as_string(hide_password=False), require_rls=True
    )
    unsafe = create_database_engine(
        admin.url.render_as_string(hide_password=False), require_rls=True
    )
    with admin.begin() as db:
        db.execute(text(f"CREATE ROLE {role} LOGIN NOSUPERUSER NOBYPASSRLS"))
    try:
        check_connection(engine)
        with pytest.raises(UnsafeRuntimeRole):
            check_connection(unsafe)
        engine.dispose()
        with admin.begin() as db:
            db.execute(text(f"CREATE TABLE {table} (id integer)"))
            db.execute(text(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY"))
            db.execute(text(f"ALTER TABLE {table} OWNER TO {role}"))
        with pytest.raises(UnsafeRuntimeRole):
            check_connection(engine)
    finally:
        engine.dispose()
        unsafe.dispose()
        with admin.begin() as db:
            db.execute(text(f"DROP TABLE IF EXISTS {table}"))
            db.execute(text(f"DROP ROLE {role}"))


def test_document_access_is_checked_before_reading_upload(library, monkeypatch):
    owner, member, outsider = (library[key] for key in ("owner", "member", "outsider"))
    base, workspace = library["base"], library["workspace"]
    project = create_project(owner, f"{BASE}/{workspace['id']}/projects")
    created = upload(owner, base, "notes.txt", b"Private synthetic notes", restricted="true")
    assert created.status_code == 201, created.text
    doc = created.json()["id"]

    async def read_must_not_run(_request):
        pytest.fail("An unauthorized upload reached the body reader")

    monkeypatch.setattr(documents, "payload", read_must_not_run)
    assert upload(member, base, "test.txt", b"sample", project_id=project["id"]).status_code == 404
    assert upload(member, f"{base}/{doc}/versions", "test.txt", b"sample").status_code == 404
    assert upload(outsider, f"{base}/{doc}/versions", "test.txt", b"sample").status_code == 404


def test_meeting_quota_uses_independent_organization_buckets(meeting_env):
    owner, _, _, outsider, org, foreign, _, _, settings, admin, _ = meeting_env
    settings.ai_workspace_runs_per_hour = 1
    a = f"{BASE}/{org['id']}/meetings"
    b = f"{BASE}/{foreign['id']}/meetings"
    first, second, independent = (
        create_meeting(owner, a),
        create_meeting(owner, a),
        create_meeting(outsider, b),
    )

    def send(client, path):
        return upload(
            client,
            path + "/source",
            "transcript.txt",
            QUOTE.encode(),
            processing_consent="true",
        )

    assert send(owner, first).status_code == 202
    limit = send(owner, second)
    assert limit.status_code == 429 and int(limit.headers["Retry-After"]) > 0
    assert owner.get(second).json()["status"] == "awaiting_upload"
    assert send(outsider, independent).status_code == 202
    with admin.begin() as db:
        db.execute(
            update(MeetingJob)
            .where(MeetingJob.organization_id.in_([UUID(org["id"]), UUID(foreign["id"])]))
            .values(state="failed")
        )


def test_live_socket_rechecks_revoked_membership(review_setup, monkeypatch):
    from fastapi import WebSocketDisconnect

    from app.api import chat_socket

    owner, _, member, _, organization, _, _, _, accounts, _, _ = review_setup
    member_id = next(
        row["id"]
        for row in owner.get(f"{BASE}/{organization['id']}/members").json()["items"]
        if row["email"] == accounts["New member"].email
    )
    monkeypatch.setattr(chat_socket, "SYNC_SECONDS", 0.02)
    with member.websocket_connect(
        f"/ws/v1/workspaces/{organization['id']}/chat", headers={"Origin": ORIGIN}
    ) as socket:
        assert socket.receive_json() == {"type": "sync"}
        assert (
            write(
                owner, f"{BASE}/{organization['id']}/members/{member_id}", method="DELETE"
            ).status_code
            == 204
        )
        with pytest.raises(WebSocketDisconnect) as closed:
            while True:
                socket.receive_json()
        assert closed.value.code == 4403


def test_invalid_text_is_rejected_without_echo_or_database_queries():
    with TestClient(app_for_test("development")) as client:
        response = write(
            client,
            "/api/v1/auth/login",
            {
                "email": "fixture@example.com",
                "password": "fake-sensitive-text\x00",
            },
        )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "invalid_input"
    assert "fake-sensitive-text" not in response.text
