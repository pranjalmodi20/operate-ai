from decimal import Decimal
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from test_health import app_for_test
from test_workspaces import runtime_database as runtime_database

from app.ai import providers
from app.api import health
from app.core.config import Settings
from app.core.deployment import validate
from app.core.telemetry import observe_ai
from app.persistence.database import UnsafeRuntimeRole, check_worker_role
from app.workers.documents import parse


def test_document_worker_extraction_is_independent_of_working_directory(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert parse("txt", b"Fixture document content")[0][-1] == "Fixture document content"


def config(**changes):
    return Settings(
        _env_file=None,
        **{
            "app_env": "production",
            "database_url": "postgresql+psycopg://api@database.example/db?sslmode=verify-full",
            "redis_url": "rediss://redis:a-fixture@redis.example/0?"
            "ssl_cert_reqs=required&ssl_check_hostname=true",
            "auth_secret": "synthetic-tests-only-never-used-outside-suite",
            "frontend_origin": "https://staging.operate.example",
            "smtp_security": "starttls",
            "document_storage": "s3",
            "document_s3_bucket": "fixture-bucket",
            **changes,
        },
    )


def test_production_validator_requires_tls_and_distinct_worker_roles():
    validate(config(), "api")
    with pytest.raises(ValueError, match="verified Redis TLS"):
        validate(
            config(redis_url="rediss://redis:fixture@redis.example/0?ssl_cert_reqs=none"), "api"
        )
    with pytest.raises(ValueError, match="sslmode=verify-full"):
        validate(config(database_url="postgresql+psycopg://worker@database.example/db"), "api")
    with pytest.raises(ValueError, match="private S3"):
        validate(config(document_storage="local"), "api")

    def url(role):
        return f"postgresql+psycopg://{role}@database.example/db?sslmode=verify-full"

    worker = {
        "intelligence_database_url": url("intelligence"),
        "document_database_url": url("document"),
        "agent_control_database_url": url("checkpoint"),
    }
    validate(config(**worker), "worker")
    with pytest.raises(ValueError, match="distinct database login"):
        validate(config(**{**worker, "agent_control_database_url": url("document")}), "worker")
    with pytest.raises(ValueError, match="MIGRATION_DATABASE_URL"):
        validate(config(), "migrate")


def test_readiness_fails_closed_without_exposing_dependency_errors(monkeypatch):
    application = app_for_test("production")
    monkeypatch.setattr(health, "schema_ready", lambda _engine: False)
    with TestClient(application) as client:
        ping = AsyncMock(return_value=True)
        monkeypatch.setattr(application.state.chat_hub.redis, "ping", ping)
        failed = client.get("/api/v1/health/ready")
        assert failed.status_code == 503
        assert failed.json()["error"]["code"] == "not_ready"
        ping.assert_not_awaited()
        assert client.get("/api/v1/health").status_code == 200
        assert client.get("/openapi.json").status_code == 404

        monkeypatch.setattr(health, "schema_ready", lambda _engine: True)
        assert client.get("/api/v1/health/ready").json() == {
            "service": "readiness",
            "status": "ok",
        }
        ping.side_effect = TimeoutError("private endpoint details")
        failed = client.get("/api/v1/health/ready")
        assert failed.status_code == 503 and "private endpoint" not in failed.text


def test_readiness_checks_live_schema(runtime_database):
    _, admin, _ = runtime_database
    assert health.schema_ready(admin)


def test_worker_role_cannot_insert_or_modify_reviewer_decisions(runtime_database):
    _, admin, _ = runtime_database
    role = f"phase19_worker_{uuid4().hex}"
    with admin.begin() as conn:
        conn.execute(text(f"CREATE ROLE {role} NOLOGIN NOSUPERUSER NOBYPASSRLS"))
        conn.execute(text(f"GRANT SELECT ON approval_decisions TO {role}"))
    try:
        with admin.connect() as connection:
            connection.execute(text(f"SET ROLE {role}"))
            connection.commit()
            try:
                check_worker_role(connection.connection.driver_connection, None)
            finally:
                connection.execute(text("RESET ROLE"))
                connection.commit()
        with admin.begin() as conn:
            conn.execute(text(f"GRANT INSERT (kind) ON approval_decisions TO {role}"))
        with admin.connect() as connection:
            connection.execute(text(f"SET ROLE {role}"))
            connection.commit()
            try:
                with pytest.raises(UnsafeRuntimeRole, match="read-only"):
                    check_worker_role(connection.connection.driver_connection, None)
            finally:
                connection.execute(text("RESET ROLE"))
                connection.commit()
    finally:
        with admin.begin() as conn:
            conn.execute(text(f"DROP OWNED BY {role}"))
            conn.execute(text(f"DROP ROLE {role}"))


def test_provider_telemetry_records_bounded_fields_and_missing_usage(monkeypatch):
    records = []
    monkeypatch.setattr(
        "app.core.telemetry.logger.info",
        lambda event, *, extra: records.append((event, extra)),
    )
    settings = config(
        ai_provider="openai",
        ai_model="fixture-model",
        openai_api_key="synthetic-provider-key",
        ai_input_usd_per_million=Decimal("2"),
        ai_output_usd_per_million=Decimal("4"),
    )
    mock = {
        "status": "completed",
        "output": [
            {"type": "message", "content": [{"type": "output_text", "text": "secret reply"}]}
        ],
        "usage": {"input_tokens": 100, "output_tokens": 50},
    }
    monkeypatch.setattr(providers, "post", lambda *_: mock)
    provider = providers.configured_provider(settings)
    provider.generate("private prompt", timeout=1, max_tokens=200)
    event, values = records[0]
    assert event == "ai_provider_attempt"
    assert values["input_tokens"] == 100 and values["output_tokens"] == 50
    assert Decimal(values["estimated_usd"]) == Decimal("0.0004")
    assert "private prompt" not in repr(records) and "secret reply" not in repr(records)
    assert "synthetic-provider-key" not in repr(records)

    with pytest.raises(ValueError):
        with observe_ai("openai", "whisper-1", "transcription"):
            raise ValueError("private failure")
    assert records[-1][1]["outcome"] == "failed"
    assert records[-1][1]["estimated_usd"] is None
    assert "private failure" not in repr(records)
