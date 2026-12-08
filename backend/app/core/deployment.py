"""Validate container configuration without displaying secret values."""

import sys
from urllib.parse import parse_qs, urlsplit

from pydantic import ValidationError
from sqlalchemy.engine import make_url

from app.api.auth_security import BrowserAuth
from app.core.config import Settings


def require_database_tls(value, name: str):
    if value is None or make_url(value.get_secret_value()).query.get("sslmode") != "verify-full":
        raise ValueError(f"{name} requires PostgreSQL TLS with sslmode=verify-full.")


def validate(settings: Settings, service: str):
    if settings.app_env != "production":
        raise ValueError("Production containers require APP_ENV=production.")
    if service == "migrate":
        require_database_tls(settings.migration_database_url, "MIGRATION_DATABASE_URL")
        return
    redis = urlsplit(settings.redis_url.get_secret_value())
    options = parse_qs(redis.query)
    if (
        redis.scheme != "rediss"
        or not redis.hostname
        or not redis.password
        or options.get("ssl_cert_reqs") != ["required"]
        or options.get("ssl_check_hostname") != ["true"]
    ):
        raise ValueError("REDIS_URL requires authentication and verified Redis TLS.")
    if service == "beat":
        return
    require_database_tls(settings.database_url, "DATABASE_URL")
    if settings.document_storage != "s3" or not settings.document_s3_bucket:
        raise ValueError("Configure private S3 document storage.")
    if settings.document_s3_endpoint:
        endpoint = urlsplit(settings.document_s3_endpoint)
        if endpoint.scheme != "https" or not endpoint.hostname or endpoint.username is not None:
            raise ValueError("The S3 endpoint must be an HTTPS URL without credentials.")
    BrowserAuth(settings)
    if service == "worker":
        roles = [
            (settings.intelligence_database_url, "INTELLIGENCE_DATABASE_URL"),
            (settings.document_database_url, "DOCUMENT_DATABASE_URL"),
            (settings.agent_control_database_url, "AGENT_CONTROL_DATABASE_URL"),
        ]
        if settings.rag_enabled:
            roles.append((settings.rag_database_url, "RAG_DATABASE_URL"))
        if settings.meeting_ai_enabled:
            roles.append((settings.meeting_database_url, "MEETING_DATABASE_URL"))
        if settings.github_client_id:
            roles.append((settings.integration_database_url, "INTEGRATION_DATABASE_URL"))
        logins = {make_url(settings.database_url.get_secret_value()).username}
        for value, name in roles:
            require_database_tls(value, name)
            login = make_url(value.get_secret_value()).username
            if not login or login in logins:
                raise ValueError(f"{name} requires a distinct database login.")
            logins.add(login)


def main():
    if len(sys.argv) != 2 or sys.argv[1] not in {"api", "worker", "beat", "migrate"}:
        raise SystemExit("Usage: python -m app.core.deployment api|worker|beat|migrate")
    try:
        config = Settings(_env_file=None)
    except ValidationError as error:
        fields = ", ".join(str(issue["loc"][0]) for issue in error.errors())
        raise SystemExit(f"Missing or invalid settings: {fields}") from None
    try:
        validate(config, sys.argv[1])
    except ValueError as error:
        raise SystemExit(str(error)) from None


if __name__ == "__main__":
    main()
