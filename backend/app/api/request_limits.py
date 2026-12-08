"""Bound request streams before JSON parsing or upload buffering."""

import re

from fastapi import Request
from starlette.datastructures import Headers
from starlette.exceptions import HTTPException
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.api.errors import handle_http_error

JSON_LIMIT = 1024 * 1024
DOCUMENT_UPLOAD = re.compile(
    r"/api/v1/workspaces/[^/]+/(?:documents(?:/[^/]+/versions)?|meetings/[^/]+/source)/?"
)
TASK_ATTACHMENT = re.compile(r"/api/v1/workspaces/[^/]+/projects/[^/]+/tasks/[^/]+/attachments/?")


def limit_for(scope: Scope) -> int:
    if scope["method"] != "POST":
        return JSON_LIMIT
    path = scope["path"]
    if DOCUMENT_UPLOAD.fullmatch(path):
        return 10 * JSON_LIMIT
    if TASK_ATTACHMENT.fullmatch(path):
        return 5 * JSON_LIMIT
    if path.rstrip("/") == "/api/v1/integrations/github/webhook":
        return 2 * JSON_LIMIT
    return JSON_LIMIT


class RequestBodyLimit:
    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        maximum = limit_for(scope)
        lengths = Headers(scope=scope).getlist("content-length")
        status = None
        if lengths:
            size = lengths[0]
            if len(lengths) != 1 or not size.isascii() or not size.isdecimal():
                status = 400
            elif len(size) > 12 or int(size) > maximum:
                status = 413
        if status:
            response = await handle_http_error(Request(scope), HTTPException(status))
            await response(scope, receive, send)
            return

        consumed = 0

        async def bounded_receive() -> Message:
            nonlocal consumed
            message = await receive()
            if message["type"] == "http.request":
                consumed += len(message.get("body", b""))
                if consumed > maximum:
                    raise HTTPException(413)
            return message

        await self.app(scope, bounded_receive, send)
