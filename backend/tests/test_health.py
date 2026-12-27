import os
from unittest.mock import MagicMock, Mock

import pytest
from fastapi.testclient import TestClient
from redis.exceptions import ConnectionError
from sqlalchemy.exc import OperationalError

from app.api import health
from app.core.background_health import HEARTBEAT_KEY
from app.core.config import Settings
from app.main import create_app


def app_for_test(environment="test"):
    return create_app(
        Settings(
            _env_file=None,
            app_env=environment,
            database_url="postgresql+psycopg://unused:unused@127.0.0.1:1/unused",
            cors_origins=["http://localhost:3000"],
            **(
                {
                    "auth_secret": "production-test-only-not-a-real-secret",
                    "frontend_origin": "https://operate.example.com",
                    "smtp_security": "starttls",
                }
                if environment == "production"
                else {}
            ),
        )
    )


def test_application_health_does_not_query_database(monkeypatch):
    probe = Mock()
    monkeypatch.setattr(health, "check_connection", probe)
    with TestClient(app_for_test()) as client:
        response = client.get("/api/v1/health")

    assert response.status_code == 200
    assert response.json() == {"service": "api", "status": "ok"}
    assert response.headers["Cache-Control"] == "no-store"
    assert response.headers["X-Request-ID"]
    probe.assert_not_called()


def test_database_health_runs_the_connectivity_probe(monkeypatch):
    probe = Mock()
    monkeypatch.setattr(health, "check_connection", probe)
    application = app_for_test()
    with TestClient(application) as client:
        response = client.get("/api/v1/health/db")
        probe.assert_called_once_with(application.state.database_engine)

    assert response.status_code == 200
    assert response.json() == {"service": "database", "status": "ok"}


@pytest.mark.parametrize(
    ("exists", "error", "code", "redis_status", "worker_status"),
    [
        (1, None, 200, "ok", "ok"),
        (0, None, 503, "ok", "stale"),
        (0, ConnectionError("private connection details"), 503, "unavailable", "unknown"),
    ],
)
def test_background_health(monkeypatch, exists, error, code, redis_status, worker_status):
    store = MagicMock()
    redis = store.__enter__.return_value
    redis.exists.return_value = exists
    redis.exists.side_effect = error
    monkeypatch.setattr(health, "heartbeat_store", Mock(return_value=store))
    with TestClient(app_for_test()) as client:
        response = client.get("/api/v1/health/background")
        assert client.get("/api/v1/health").status_code == 200

    redis.exists.assert_called_once_with(HEARTBEAT_KEY)
    assert response.status_code == code
    assert response.json() == {"redis": redis_status, "scheduled_worker": worker_status}


def test_database_failure_returns_safe_503_and_keeps_liveness(monkeypatch):
    private_value = "sensitive-database-details"
    failure = OperationalError(None, None, RuntimeError(private_value))
    monkeypatch.setattr(health, "check_connection", Mock(side_effect=failure))
    with TestClient(app_for_test("development")) as client:
        response = client.get("/api/v1/health/db", headers={"Origin": "http://localhost:3000"})
        assert client.get("/api/v1/health").status_code == 200

    assert response.status_code == 503
    assert response.headers["Access-Control-Allow-Origin"] == "http://localhost:3000"
    assert response.json() == {
        "error": {
            "code": "database_unavailable",
            "message": "The database check could not be completed.",
            "request_id": response.headers["X-Request-ID"],
            "details": [],
        }
    }
    assert private_value not in response.text


def test_unknown_route_and_method_use_error_envelope():
    with TestClient(app_for_test()) as client:
        not_found = client.get("/api/v1/unknown")
        wrong_method = client.post("/api/v1/health")

    assert not_found.status_code == 404
    assert not_found.json()["error"]["code"] == "not_found"
    assert wrong_method.status_code == 405
    assert wrong_method.headers["Allow"] == "GET"
    assert wrong_method.json()["error"]["request_id"] == wrong_method.headers["X-Request-ID"]


def test_unexpected_exception_returns_safe_500(monkeypatch):
    monkeypatch.setattr(
        health, "check_connection", Mock(side_effect=RuntimeError("private failure"))
    )
    with TestClient(app_for_test()) as client:
        response = client.get("/api/v1/health/db")

    assert response.status_code == 500
    assert response.json()["error"]["code"] == "internal_error"
    assert "private failure" not in response.text


@pytest.mark.parametrize(
    ("environment", "origin", "allowed"),
    [
        ("development", "http://localhost:3000", True),
        ("development", "http://untrusted.example", False),
        ("production", "http://localhost:3000", False),
    ],
)
def test_cors_only_allows_configured_development_origins(environment, origin, allowed):
    with TestClient(app_for_test(environment)) as client:
        response = client.get("/api/v1/health", headers={"Origin": origin})
        preflight = client.options(
            "/api/v1/health", headers={"Origin": origin, "Access-Control-Request-Method": "GET"}
        )

    assert response.headers.get("Access-Control-Allow-Origin") == (origin if allowed else None)
    assert preflight.headers.get("Access-Control-Allow-Origin") == (origin if allowed else None)


def test_live_postgres_health():
    database_url = os.getenv("TEST_DATABASE_URL")
    if not database_url:
        pytest.skip("Set TEST_DATABASE_URL to run the PostgreSQL connectivity test.")

    settings = Settings(_env_file=None, app_env="test", database_url=database_url)
    with TestClient(create_app(settings)) as client:
        response = client.get("/api/v1/health/db")

    assert response.status_code == 200
    assert response.json() == {"service": "database", "status": "ok"}
