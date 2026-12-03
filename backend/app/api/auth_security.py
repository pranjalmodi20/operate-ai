import re
from datetime import UTC, datetime
from hmac import compare_digest
from hmac import digest as hmac_digest

from fastapi import Request, Response
from starlette.requests import HTTPConnection

from app.core.config import Settings
from app.domain.identity import IdentityError, SessionTokens, new_token

TOKEN = re.compile(r"[A-Za-z0-9_-]{43}")
CSRF_HEADER = "X-CSRF-Token"


class BrowserAuth:
    def __init__(self, settings: Settings):
        self.secure = settings.app_env == "production"
        self.settings = settings
        secret = settings.auth_secret.get_secret_value() if settings.auth_secret else None
        if self.secure and (
            secret is None
            or len(secret) < 32
            or not settings.frontend_origin.startswith("https://")
            or settings.smtp_security == "none"
        ):
            raise ValueError("Production auth requires AUTH_SECRET, HTTPS and encrypted SMTP")
        if bool(settings.smtp_username) != bool(settings.smtp_password):
            raise ValueError("Configure both SMTP_USERNAME and SMTP_PASSWORD")
        if settings.smtp_username and settings.smtp_security == "none":
            raise ValueError("SMTP credentials require an encrypted connection")
        self.key = (secret or new_token()).encode()
        prefix = "__Host-" if self.secure else ""
        self.access = f"{prefix}operate_access"
        self.refresh = f"{prefix}operate_refresh"
        self.seed = f"{prefix}operate_csrf"
        self.origins = {settings.frontend_origin}
        if settings.app_env == "development":
            self.origins.update(settings.cors_origins)

    def set_cookie(self, response: Response, key: str, value: str, max_age: int) -> None:
        response.set_cookie(
            key, value, max_age=max_age, path="/", secure=self.secure, httponly=True, samesite="lax"
        )

    def set_session(self, response: Response, tokens: SessionTokens) -> None:
        remaining = max(1, int((tokens.expires_at - datetime.now(UTC)).total_seconds()) + 1)
        self.set_cookie(
            response, self.access, tokens.access, min(self.settings.access_token_seconds, remaining)
        )
        self.set_cookie(response, self.refresh, tokens.refresh, remaining)

    def clear_session(self, response: Response) -> None:
        for key in (self.access, self.refresh, self.seed):
            response.delete_cookie(key, path="/", secure=self.secure, httponly=True, samesite="lax")

    def cookie(self, request: HTTPConnection, key: str) -> str | None:
        value = request.cookies.get(key, "")
        return value if TOKEN.fullmatch(value) else None

    def proof(self, request: Request, seed: str) -> str:
        refresh = self.cookie(request, self.refresh) or ""
        return hmac_digest(self.key, f"{seed}:{refresh}".encode(), "sha256").hex()

    def issue_csrf(self, request: Request, response: Response) -> str:
        if request.headers.get("Origin") not in self.origins | {None}:
            raise self.csrf_error()
        seed = self.cookie(request, self.seed)
        if seed is None:
            seed = new_token()
            self.set_cookie(response, self.seed, seed, self.settings.refresh_token_seconds)
        return self.proof(request, seed)

    @staticmethod
    def csrf_error() -> IdentityError:
        return IdentityError(403, "csrf_invalid", "The request could not be verified. Try again.")

    def require_csrf(self, request: Request) -> None:
        seed = self.cookie(request, self.seed)
        proof = request.headers.get(CSRF_HEADER, "")
        if (
            request.headers.get("Origin") not in self.origins
            or seed is None
            or len(proof) != 64
            or not proof.isascii()
            or not compare_digest(self.proof(request, seed), proof)
        ):
            raise self.csrf_error()
