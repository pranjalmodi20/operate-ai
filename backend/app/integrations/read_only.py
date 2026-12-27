import hashlib
import json
from base64 import urlsafe_b64encode
from datetime import UTC, datetime
from typing import Literal
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import Request, build_opener

from pydantic import ValidationError

from app.ai.providers import NoRedirect
from app.integrations.github import TokenSet, Unavailable, retry_delay

ProviderId = Literal["google_drive", "google_calendar", "slack"]
GOOGLE_IDENTITY = ("openid", "https://www.googleapis.com/auth/userinfo.email")
SLACK_TYPES = ("public_channel", "private_channel", "im", "mpim")
SCOPES = {
    "google_drive": (*GOOGLE_IDENTITY, "https://www.googleapis.com/auth/drive.readonly"),
    "google_calendar": (*GOOGLE_IDENTITY, "https://www.googleapis.com/auth/calendar.readonly"),
    "slack": tuple(
        f"{kind}:{access}"
        for kind in ("channels", "groups", "im", "mpim")
        for access in ("read", "history")
    ),
}
REVOKED = {
    "invalid_auth",
    "token_revoked",
    "token_expired",
    "invalid_grant",
    "invalid_refresh_token",
}


def request_json(url, *, token=None, params=None, form=None, text=False):
    headers = {"Accept": "text/plain" if text else "application/json", "User-Agent": "Operate-AI"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    if form is not None:
        headers["Content-Type"] = "application/x-www-form-urlencoded"
    if params:
        url += "?" + urlencode(params)
    request = Request(
        url, headers=headers, data=urlencode(form).encode() if form is not None else None
    )
    try:
        with build_opener(NoRedirect()).open(request, timeout=7) as response:
            if text:
                return response.read(4096).decode(errors="replace")
            limit = 1024 * 1024
            raw = response.read(limit + 1)
            if len(raw) <= limit:
                data = json.loads(raw)
                if isinstance(data, dict):
                    return data
    except HTTPError as exc:
        if exc.code == 429:
            raise Unavailable("rate_limited", retry_delay(exc.headers)) from None
        if exc.code == 400 and form is not None:
            raise Unavailable("reconnect_required") from None
        if exc.code == 401:
            raise Unavailable("reconnect_required") from None
        if exc.code in (403, 404):
            raise Unavailable("access_revoked") from None
        raise Unavailable("provider_unavailable") from None
    except (OSError, URLError, TimeoutError):
        raise Unavailable("provider_unavailable") from None
    except (ValueError, RecursionError):
        pass
    raise Unavailable("invalid_response")


def field(data, key, limit=250):
    value = data.get(key)
    return value[:limit] if isinstance(value, str) else ""


def identifier(data, key):
    value = field(data, key, 501)
    if not value or len(value) > 500 or value in {".", ".."} or any(c in value for c in "/\\\x00"):
        raise Unavailable("invalid_response")
    return value


def items(data, key):
    value = data.get(key, [])
    if not isinstance(value, list) or any(not isinstance(row, dict) for row in value):
        raise Unavailable("invalid_response")
    return value[:30]


def page(rows, cursor=""):
    return {"items": rows, "next_cursor": cursor or None}


class Connector:
    def __init__(self, provider_id, client_id, secret, callback):
        self.id = provider_id
        self.client_id = client_id
        self.secret = secret
        self.callback = callback
        self.scopes = SCOPES[provider_id]
        self.slack = provider_id == "slack"

    def authorization_url(self, state, verifier):
        params = {
            "client_id": self.client_id,
            "redirect_uri": self.callback,
            "state": state,
        }
        if self.slack:
            url = "https://slack.com/oauth/v2/authorize"
            params.update(scope="", user_scope=",".join(self.scopes))
        else:
            url = "https://accounts.google.com/o/oauth2/v2/auth"
            challenge = (
                urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
            )
            params.update(
                scope=" ".join(self.scopes),
                response_type="code",
                access_type="offline",
                prompt="consent",
                code_challenge=challenge,
                code_challenge_method="S256",
            )
        return url + "?" + urlencode(params)

    def token(self, *, refresh_token=None, **params):
        url = (
            "https://slack.com/api/oauth.v2.access"
            if self.slack
            else "https://oauth2.googleapis.com/token"
        )
        data = request_json(
            url,
            form={
                "client_id": self.client_id,
                "client_secret": self.secret.get_secret_value(),
                **params,
            },
        )
        if self.slack:
            self.check_slack(data)
            if refresh_token is None:
                data = data.get("authed_user")
            if not isinstance(data, dict) or data.get("token_type") != "user":
                raise Unavailable("invalid_token_response")
        returned = field(data, "scope", 2048).replace(",", " ").split()
        normalized = {
            "https://www.googleapis.com/auth/userinfo.email" if scope == "email" else scope
            for scope in returned
        }
        if (normalized or refresh_token is None) and normalized != set(self.scopes):
            raise Unavailable("invalid_permissions")
        if not self.slack and refresh_token and not data.get("refresh_token"):
            data["refresh_token"] = refresh_token
        try:
            return TokenSet.model_validate({**data, "token_type": "bearer"})
        except ValidationError:
            raise Unavailable("invalid_token_response") from None

    def exchange(self, code, verifier):
        params = {} if self.slack else {"code_verifier": verifier}
        return self.token(
            code=code,
            redirect_uri=self.callback,
            grant_type="authorization_code",
            **params,
        )

    def refresh(self, refresh_token):
        return self.token(grant_type="refresh_token", refresh_token=refresh_token)

    @staticmethod
    def check_slack(data):
        if data.get("ok") is True:
            return data
        code = data.get("error")
        if isinstance(code, str) and code in REVOKED | {"missing_scope", "account_inactive"}:
            raise Unavailable("reconnect_required")
        if code in ("channel_not_found", "not_in_channel"):
            raise Unavailable("access_revoked")
        raise Unavailable("provider_unavailable")

    def slack_get(self, method, token, params=None):
        return self.check_slack(
            request_json("https://slack.com/api/" + method, token=token, params=params)
        )

    def account(self, token):
        if self.slack:
            data = self.slack_get("auth.test", token)
            return f"{identifier(data, 'team_id')}:{identifier(data, 'user_id')}", field(
                data, "team"
            ) or "Slack account"
        data = request_json("https://openidconnect.googleapis.com/v1/userinfo", token=token)
        return identifier(data, "sub"), field(data, "email") or "Google account"

    def preview(self, token, resource=None, cursor=None):
        if self.id == "google_drive":
            return self.drive(token, resource, cursor)
        if self.id == "google_calendar":
            return self.calendar(token, resource, cursor)
        return self.slack_preview(token, resource, cursor)

    @staticmethod
    def drive(token, resource, cursor):
        base = "https://www.googleapis.com/drive/v3/files"
        if resource:
            url = base + "/" + quote(resource, safe="")
            file = request_json(
                url,
                token=token,
                params={"supportsAllDrives": "true", "fields": "id,name,mimeType,trashed"},
            )
            if file.get("trashed") is True:
                raise Unavailable("access_revoked")
            mime = field(file, "mimeType")
            content = ""
            if mime == "application/vnd.google-apps.document":
                content = request_json(
                    url + "/export", token=token, params={"mimeType": "text/plain"}, text=True
                )
            elif mime in {"text/plain", "text/markdown", "text/csv"}:
                content = request_json(
                    url,
                    token=token,
                    params={"alt": "media", "supportsAllDrives": "true"},
                    text=True,
                )
            return page(
                [
                    {
                        "id": identifier(file, "id"),
                        "label": field(file, "name"),
                        "description": content or mime,
                    }
                ]
            )
        params = {
            "q": "trashed = false",
            "fields": "nextPageToken,files(id,name,mimeType)",
            "pageSize": 20,
            "supportsAllDrives": "true",
            "includeItemsFromAllDrives": "true",
            "corpora": "user",
        }
        if cursor:
            params["pageToken"] = cursor
        data = request_json(base, token=token, params=params)
        return page(
            [
                {
                    "id": identifier(row, "id"),
                    "label": field(row, "name"),
                    "description": field(row, "mimeType"),
                }
                for row in items(data, "files")
            ],
            field(data, "nextPageToken", 2048),
        )

    @staticmethod
    def calendar(token, resource, cursor):
        base = "https://www.googleapis.com/calendar/v3"
        params = {"maxResults": 20}
        if cursor:
            params["pageToken"] = cursor
        if resource:
            today = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
            params.update(
                singleEvents="true",
                orderBy="startTime",
                timeMin=today.isoformat(timespec="seconds"),
            )
            path = f"/calendars/{quote(resource, safe='')}/events"
        else:
            path = "/users/me/calendarList"
            params.update(showHidden="true", minAccessRole="reader")
        data = request_json(base + path, token=token, params=params)
        output = []
        for row in items(data, "items"):
            start = row.get("start")
            description = (
                (field(start, "dateTime") or field(start, "date"))
                if isinstance(start, dict)
                else ""
            )
            output.append(
                {
                    "id": identifier(row, "id"),
                    "label": field(row, "summary") or "Untitled event",
                    "description": description,
                }
            )
        return page(output, field(data, "nextPageToken", 2048))

    def slack_preview(self, token, resource, cursor):
        params = {"limit": 15}
        if cursor:
            params["cursor"] = cursor
        if resource:
            params["channel"] = resource
            data = self.slack_get("conversations.history", token, params)
            output = [
                {
                    "id": identifier(row, "ts"),
                    "label": field(row, "user") or "Slack message",
                    "description": field(row, "text", 2000),
                }
                for row in items(data, "messages")
            ]
        else:
            params.update(types=",".join(SLACK_TYPES), exclude_archived="true")
            data = self.slack_get("conversations.list", token, params)
            types = {
                "is_im": "Direct message",
                "is_mpim": "Group message",
                "is_private": "Private channel",
            }
            output = [
                {
                    "id": identifier(row, "id"),
                    "label": field(row, "name") or field(row, "user") or "Slack conversation",
                    "description": next(
                        (label for key, label in types.items() if row.get(key) is True),
                        "Public channel",
                    ),
                }
                for row in items(data, "channels")
            ]
        metadata = data.get("response_metadata")
        return page(
            output, field(metadata, "next_cursor", 2048) if isinstance(metadata, dict) else ""
        )
