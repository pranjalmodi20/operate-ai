from decimal import Decimal
from typing import Literal
from urllib.parse import urlsplit

from pydantic import Field, PostgresDsn, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", hide_input_in_errors=True
    )

    app_env: Literal["development", "test", "production"] = "development"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    database_url: SecretStr
    migration_database_url: SecretStr | None = None
    agent_control_database_url: SecretStr | None = None
    agent_token_budget: int = Field(default=24000, ge=2000, le=100000)
    rag_enabled: bool = False
    rag_database_url: SecretStr | None = None
    rag_embedding_provider: Literal["openai", "gemini"] | None = None
    rag_embedding_model: str | None = Field(default=None, pattern=r"^[A-Za-z0-9_.-]{1,100}$")
    meeting_database_url: SecretStr | None = None
    meeting_ai_enabled: bool = False
    meeting_transcription: Literal["openai"] | None = None
    meeting_transcription_model: Literal["whisper-1"] = "whisper-1"
    document_database_url: SecretStr | None = None
    document_storage: Literal["local", "s3"] = "local"
    document_local_path: str = ".document-storage"
    document_s3_bucket: str | None = None
    document_s3_endpoint: str | None = None
    document_s3_region: str = "us-east-1"
    intelligence_database_url: SecretStr | None = None
    prediction_model_directory: str | None = None
    integration_database_url: SecretStr | None = None
    integration_encryption_key: SecretStr | None = None
    github_client_id: str | None = None
    github_client_secret: SecretStr | None = None
    github_webhook_secret: SecretStr | None = None
    github_callback_url: str | None = None
    google_client_id: str | None = None
    google_client_secret: SecretStr | None = None
    google_drive_callback_url: str | None = None
    google_calendar_callback_url: str | None = None
    slack_client_id: str | None = None
    slack_client_secret: SecretStr | None = None
    slack_callback_url: str | None = None
    redis_url: SecretStr = SecretStr("redis://127.0.0.1:6379/0")
    cors_origins: list[str] = ["http://localhost:3000", "http://127.0.0.1:3000"]
    frontend_origin: str = "http://127.0.0.1:3000"
    auth_secret: SecretStr | None = None
    access_token_seconds: int = Field(default=600, ge=1, le=900)
    refresh_token_seconds: int = Field(default=1_209_600, ge=60, le=2_592_000)
    smtp_host: str = "127.0.0.1"
    smtp_port: int = Field(default=1025, ge=1, le=65535)
    smtp_security: Literal["none", "starttls", "tls"] = "none"
    smtp_sender: str = "accounts@operate-ai.test"
    smtp_username: str | None = None
    smtp_password: SecretStr | None = None

    ai_provider: Literal["openai", "gemini"] | None = None
    ai_model: str | None = None
    openai_api_key: SecretStr | None = None
    gemini_api_key: SecretStr | None = None
    ai_timeout_seconds: int = Field(default=12, ge=1, le=20)
    ai_max_attempts: int = Field(default=2, ge=1, le=2)
    ai_max_output_tokens: int = Field(default=8000, ge=1000, le=16000)
    ai_runs_per_hour: int = Field(default=8, ge=1, le=100)
    ai_workspace_runs_per_hour: int = Field(default=24, ge=1, le=500)
    ai_input_usd_per_million: Decimal | None = Field(default=None, ge=0)
    ai_output_usd_per_million: Decimal | None = Field(default=None, ge=0)
    ai_embedding_usd_per_million: Decimal | None = Field(default=None, ge=0)

    @field_validator("frontend_origin")
    @classmethod
    def validate_frontend_origin(cls, value: str) -> str:
        url = urlsplit(value)
        if (
            url.scheme not in {"http", "https"}
            or not url.hostname
            or url.username is not None
            or url.path
            or url.query
            or url.fragment
            or value != f"{url.scheme}://{url.netloc}"
        ):
            raise ValueError("Use an HTTP(S) origin without a trailing slash")
        return value

    @field_validator(
        "database_url",
        "migration_database_url",
        "intelligence_database_url",
        "integration_database_url",
        "rag_database_url",
        "agent_control_database_url",
    )
    @classmethod
    def validate_database_url(cls, value: SecretStr | None) -> SecretStr | None:
        if value is None:
            return None
        try:
            url = PostgresDsn(value.get_secret_value())
        except ValueError:
            raise ValueError("Expected a PostgreSQL connection URL") from None
        if url.scheme != "postgresql+psycopg" or not url.path or url.path == "/":
            raise ValueError("Use postgresql+psycopg and include a database name")
        return value

    @field_validator("cors_origins")
    @classmethod
    def reject_wildcard_origin(cls, origins: list[str]) -> list[str]:
        if "*" in origins:
            raise ValueError("Configure explicit development CORS origins")
        return origins
