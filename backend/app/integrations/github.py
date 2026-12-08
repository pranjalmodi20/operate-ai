import hashlib
import hmac
import json
from base64 import urlsafe_b64encode
from datetime import UTC, datetime
from typing import Annotated, Literal
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, build_opener

from pydantic import (
    AwareDatetime,
    BaseModel,
    Field,
    StringConstraints,
    ValidationError,
    field_validator,
)

from app.ai.providers import NoRedirect

API = "https://api.github.com"
AUTH = "https://github.com/login/oauth"
PERMISSIONS = {"metadata": "read", "pull_requests": "read"}
MAX_BYTES = 8 * 1024 * 1024
Id = Annotated[int, Field(strict=True, gt=0, le=2**63 - 1)]
RepositoryName = Annotated[
    str, StringConstraints(pattern=r"^[A-Za-z0-9_.-]{1,100}/[A-Za-z0-9_.-]{1,100}$")
]


class Unavailable(Exception):
    def __init__(self, code: str, retry_after: int = 0):
        super().__init__(code)
        self.code = code
        self.retry_after = retry_after


class TokenSet(BaseModel):
    access_token: Annotated[str, Field(min_length=10, max_length=1024)]
    refresh_token: Annotated[str, Field(min_length=10, max_length=1024)]
    expires_in: Annotated[int, Field(gt=0, le=86400)]
    token_type: Literal["bearer"]


class Installation(BaseModel):
    id: Id
    permissions: dict[str, str]
    suspended_at: AwareDatetime | None = None

    @property
    def readable(self):
        return not self.suspended_at and self.permissions == PERMISSIONS


class Repository(BaseModel):
    id: Id
    full_name: RepositoryName
    private: bool

    @field_validator("full_name")
    @classmethod
    def valid_segments(cls, value):
        if any(segment in (".", "..") for segment in value.split("/")):
            raise ValueError("Invalid repository name.")
        return value


class PullRequest(BaseModel):
    id: Id
    number: Id
    title: Annotated[str, Field(max_length=300)]
    state: Literal["open", "closed"]
    draft: bool
    updated_at: AwareDatetime


def verify_signature(secret, body: bytes, supplied: str) -> bool:
    if not secret or not supplied.startswith("sha256=") or len(supplied) != 71:
        return False
    expected = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected.encode(), supplied.encode())


def retry_delay(headers):
    wait = headers.get("Retry-After", "")
    if wait.isascii() and wait.isdecimal() and len(wait) <= 8:
        return min(3600, max(60, int(wait)))
    reset = headers.get("X-RateLimit-Reset", "")
    if reset.isascii() and reset.isdecimal() and len(reset) <= 12:
        delta = int(reset) - int(datetime.now(UTC).timestamp())
        return min(3600, max(60, delta))
    return 60


def send(url, *, token=None, form=None, etag=None):
    headers = {"Accept": "application/json", "User-Agent": "Operate-AI"}
    if token:
        headers.update(
            Authorization=f"Bearer {token}",
            Accept="application/vnd.github+json",
            **{"X-GitHub-Api-Version": "2026-03-10"},
        )
    if etag:
        headers["If-None-Match"] = etag
    if form:
        headers["Content-Type"] = "application/x-www-form-urlencoded"
    request = Request(url, headers=headers, data=urlencode(form).encode() if form else None)
    try:
        with build_opener(NoRedirect()).open(request, timeout=8) as response:
            raw = response.read(MAX_BYTES + 1)
            if len(raw) <= MAX_BYTES:
                return json.loads(raw), response.headers.get("ETag")
    except HTTPError as exc:
        if exc.code == 304:
            return None, etag
        if (
            exc.code == 429
            or exc.code == 403
            and (
                exc.headers.get("Retry-After")
                or exc.headers.get("X-RateLimit-Remaining") == "0"
                or b"rate limit" in exc.read(4096).lower()
            )
        ):
            raise Unavailable("rate_limited", retry_delay(exc.headers)) from None
        if exc.code == 401:
            raise Unavailable("reconnect_required") from None
        if exc.code in (403, 404, 451):
            raise Unavailable("access_revoked") from None
        raise Unavailable("provider_unavailable") from None
    except (URLError, TimeoutError, OSError):
        raise Unavailable("provider_unavailable") from None
    except (ValueError, RecursionError):
        pass
    raise Unavailable("invalid_response")


class GitHub:
    def __init__(self, settings):
        self.settings = settings

    def authorization_url(self, state, verifier):
        challenge = (
            urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
        )
        return f"{AUTH}/authorize?" + urlencode(
            {
                "client_id": self.settings.github_client_id,
                "redirect_uri": self.settings.github_callback_url,
                "state": state,
                "code_challenge": challenge,
                "code_challenge_method": "S256",
                "scope": "offline_access",
            }
        )

    def token(self, **extra):
        data, _ = send(
            f"{AUTH}/access_token",
            form={
                "client_id": self.settings.github_client_id,
                "client_secret": self.settings.github_client_secret.get_secret_value(),
                **extra,
            },
        )
        try:
            if isinstance(data, dict) and data.get("error"):
                raise Unavailable("reconnect_required")
            return TokenSet.model_validate(data)
        except ValidationError:
            raise Unavailable("invalid_token_response") from None

    def exchange(self, code, verifier):
        return self.token(
            code=code,
            code_verifier=verifier,
            redirect_uri=self.settings.github_callback_url,
        )

    def refresh(self, refresh_token):
        return self.token(grant_type="refresh_token", refresh_token=refresh_token)

    def get(self, path, token, etag=None):
        return send(API + path, token=token, etag=etag)

    def account(self, token):
        body, _ = self.get("/user", token)
        if (
            not isinstance(body, dict)
            or type(body.get("id")) is not int
            or not 0 < body["id"] < 2**63
            or not isinstance(body.get("login"), str)
            or not 0 < len(body["login"]) <= 100
        ):
            raise Unavailable("invalid_response")
        return body["id"], body["login"]

    def list_pages(self, path, token, key, model, *, limit=5):
        try:
            for page in range(1, limit + 1):
                body, _ = self.get(f"{path}?per_page=100&page={page}", token)
                rows = body[key]
                if not isinstance(rows, list) or len(rows) > 100:
                    raise ValueError
                yield from (model.model_validate(row) for row in rows)
                if len(rows) < 100:
                    break
        except (ValueError, KeyError, TypeError):
            raise Unavailable("invalid_response") from None

    def installations(self, token):
        return (
            row
            for row in self.list_pages("/user/installations", token, "installations", Installation)
            if row.readable
        )

    def repositories(self, token, installation):
        return self.list_pages(
            f"/user/installations/{installation}/repositories",
            token,
            "repositories",
            Repository,
        )

    def repository(self, token, installation_id, repository_id):
        if not any(row.id == installation_id for row in self.installations(token)):
            raise Unavailable("access_revoked")
        repo = next(
            (row for row in self.repositories(token, installation_id) if row.id == repository_id),
            None,
        )
        if repo is None:
            raise Unavailable("access_revoked")
        return repo

    def pull_requests(self, token, repo, etag=None):
        body, tag = self.get(
            f"/repos/{repo.full_name}/pulls?state=all&sort=updated&direction=desc&per_page=100",
            token,
            etag,
        )
        if body is None:
            return None, tag
        if not isinstance(body, list) or len(body) > 100:
            raise Unavailable("invalid_response")
        try:
            return [PullRequest.model_validate(item) for item in body], tag
        except ValidationError:
            raise Unavailable("invalid_response") from None
