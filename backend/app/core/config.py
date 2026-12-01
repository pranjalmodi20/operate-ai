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

    @field_validator("database_url", "migration_database_url")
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
