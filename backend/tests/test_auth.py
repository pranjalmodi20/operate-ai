import os
from datetime import timedelta
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.api import auth
from app.core.config import Settings
from app.domain.identity import digest
from app.main import create_app
from app.persistence.identity import AuthSession, EmailChallenge, User, utcnow

ORIGIN = "http://127.0.0.1:3000"
BASE = "/api/v1/auth"
PASSWORD = "test fixture initial password"
NEW_PASSWORD = "test fixture replacement password"


@pytest.fixture
def account(monkeypatch):
    url = os.getenv("TEST_DATABASE_URL")
    if not url:
        pytest.skip("Set TEST_DATABASE_URL to a migrated PostgreSQL test database.")
    email = f"user-{uuid4().hex}@example.com"
    deliveries = []
    monkeypatch.setattr(
        auth, "deliver_password_reset", lambda _cfg, *message: deliveries.append(message)
    )
    app = create_app(Settings(_env_file=None, app_env="test", database_url=url))
    with TestClient(app, client=(f"auth-test-{uuid4().hex}", 50000)) as client:
        yield client, app.state.database_engine, email, deliveries


def mutate(client, path, data=None, method="POST"):
    csrf = client.get(f"{BASE}/csrf", headers={"Origin": ORIGIN}).json()["csrf_token"]
    return client.request(
        method, f"{BASE}/{path}", json=data, headers={"Origin": ORIGIN, "X-CSRF-Token": csrf}
    )


def register(client, email):
    return mutate(
        client, "register", {"name": "Example User", "email": email, "password": PASSWORD}
    )


def login(client, email, password=PASSWORD):
    return mutate(client, "login", {"email": email, "password": password})


def test_csrf_and_unauthorized_access(account):
    client, _, email, _ = account
    assert client.get(f"{BASE}/session").status_code == 401
    assert mutate(client, "profile", {"name": "Unauthorized"}, "PATCH").status_code == 401
    body = {"email": email, "password": PASSWORD}
    assert client.post(f"{BASE}/login", json=body, headers={"Origin": ORIGIN}).status_code == 403
    proof = client.get(f"{BASE}/csrf").json()["csrf_token"]
    response = client.post(
        f"{BASE}/login",
        json=body,
        headers={"Origin": "https://other.example.com", "X-CSRF-Token": proof},
    )
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "csrf_invalid"


def test_registration_signs_in_without_email(account):
    client, engine, email, deliveries = account
    created = register(client, email.upper())
    assert created.status_code == 201
    assert created.json()["email"] == email
    assert created.json()["email_verified_at"] is None
    assert client.get(f"{BASE}/session").status_code == 200
    assert register(client, email).status_code == 409
    assert deliveries == []
    assert mutate(client, "logout").status_code == 204
    assert login(client, email, "incorrect").status_code == 401
    response = login(client, email)
    assert response.status_code == 200
    assert response.json()["email"] == email
    assert "password_hash" not in response.json()
    assert response.json()["email_verified_at"] is None
    assert len(response.headers.get_list("set-cookie")) == 2
    assert all("HttpOnly" in value for value in response.headers.get_list("set-cookie"))
    with Session(engine) as db:
        user = db.scalar(select(User).where(User.email == email))
        assert user.password_hash.startswith("$argon2id$")


def test_expired_access_refresh_and_refresh_replay(account):
    client, engine, email, deliveries = account
    assert register(client, email).status_code == 201
    assert login(client, email).status_code == 200
    access = client.cookies.get("operate_access")
    old_refresh = client.cookies.get("operate_refresh")
    with Session(engine) as db, db.begin():
        db.execute(
            update(AuthSession)
            .where(AuthSession.access_digest == digest(access))
            .values(access_expires_at=utcnow() - timedelta(seconds=1))
        )
    assert client.get(f"{BASE}/session").status_code == 401
    assert mutate(client, "refresh").status_code == 204
    assert client.cookies.get("operate_refresh") != old_refresh
    assert client.get(f"{BASE}/session").status_code == 200
    replay = TestClient(client.app)
    replay.cookies.set("operate_refresh", old_refresh)
    assert mutate(replay, "refresh").status_code == 401
    assert client.get(f"{BASE}/session").status_code == 401
    assert mutate(client, "refresh").status_code == 401


def test_expired_refresh_token_cannot_renew_session(account):
    client, engine, email, deliveries = account
    assert register(client, email).status_code == 201
    assert login(client, email).status_code == 200
    access = client.cookies.get("operate_access")
    with Session(engine) as db, db.begin():
        db.execute(
            update(AuthSession)
            .where(AuthSession.access_digest == digest(access))
            .values(expires_at=utcnow() - timedelta(seconds=1))
        )
    assert mutate(client, "refresh").status_code == 401
    assert client.get(f"{BASE}/session").status_code == 401


def test_logout_revokes_tokens(account):
    client, _, email, deliveries = account
    assert register(client, email).status_code == 201
    assert login(client, email).status_code == 200
    access = client.cookies.get("operate_access")
    refresh = client.cookies.get("operate_refresh")
    assert mutate(client, "logout").status_code == 204
    assert client.cookies.get("operate_access") is None
    assert client.cookies.get("operate_refresh") is None
    client.cookies.set("operate_access", access)
    client.cookies.set("operate_refresh", refresh)
    assert client.get(f"{BASE}/session").status_code == 401
    assert mutate(client, "refresh").status_code == 401


def test_reset_expiry_reuse_and_session_revocation(account):
    client, engine, email, deliveries = account
    assert register(client, email).status_code == 201
    assert login(client, email).status_code == 200
    payload = {"email": email}
    reset = "password-reset/confirm"
    accepted = mutate(client, "password-reset/request", payload)
    unknown = mutate(
        client, "password-reset/request", {"email": f"unknown-{uuid4().hex}@example.com"}
    )
    assert accepted.status_code == unknown.status_code == 202
    assert accepted.json() == unknown.json() == {"status": "accepted"}
    token = deliveries[-1][1]
    with Session(engine) as db, db.begin():
        db.get(EmailChallenge, digest(token)).expires_at = utcnow() - timedelta(seconds=1)
    assert mutate(client, reset, {"token": token, "new_password": NEW_PASSWORD}).status_code == 400
    assert mutate(client, "password-reset/request", payload).status_code == 202
    data = {"token": deliveries[-1][1], "new_password": NEW_PASSWORD}
    assert mutate(client, reset, data).status_code == 204
    assert mutate(client, reset, data).status_code == 400
    assert client.get(f"{BASE}/session").status_code == 401
    assert login(client, email).status_code == 401
    assert login(client, email, NEW_PASSWORD).status_code == 200


def test_change_profile_password_and_limit_login(account):
    client, _, email, deliveries = account
    assert register(client, email).status_code == 201
    assert login(client, email).status_code == 200
    response = mutate(client, "profile", {"name": "New Name"}, "PATCH")
    assert response.status_code == 200
    assert response.json()["name"] == "New Name"
    change = {"current_password": "wrong", "new_password": NEW_PASSWORD}
    assert mutate(client, "password", change).status_code == 400
    change["current_password"] = PASSWORD
    assert mutate(client, "password", change).status_code == 204
    assert client.get(f"{BASE}/session").status_code == 401
    for _ in range(7):
        assert login(client, email, "wrong").status_code == 401
    response = login(client, email, NEW_PASSWORD)
    assert response.status_code == 429
    assert int(response.headers["Retry-After"]) > 0


def test_production_csrf_cookie_uses_secure_host_prefix():
    settings = Settings(
        _env_file=None,
        app_env="production",
        database_url="postgresql+psycopg://unused:unused@127.0.0.1:1/unused",
        frontend_origin="https://operate.example.com",
        auth_secret="production-test-only-not-a-real-secret",
        smtp_security="starttls",
    )
    with TestClient(create_app(settings), base_url=settings.frontend_origin) as client:
        response = client.get(f"{BASE}/csrf")
    cookie = response.headers["Set-Cookie"]
    assert cookie.startswith("__Host-operate_csrf=")
    assert "Secure" in cookie and "HttpOnly" in cookie and "Path=/" in cookie
    assert "Domain=" not in cookie
