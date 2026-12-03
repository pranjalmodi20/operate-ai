from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, Query, Request
from pydantic import AfterValidator, Field, StrictBool, StringConstraints
from sqlalchemy import select

from app.api.auth import Database, Input, Name, csrf_protected
from app.api.organizations import ReadScope, WriteScope
from app.api.projects import Revision
from app.domain import chat
from app.persistence.identity import User

router = APIRouter(prefix="/api/v1/workspaces/{workspace_id}/chat", tags=["Collaboration"])
channel_path = "/channels/{channel_id}"
member_path = channel_path + "/members/{membership_id}"
message_path = channel_path + "/messages/{message_id}"


def valid_text(value: str) -> str:
    if "\x00" in value:
        raise ValueError("Text cannot contain a null character.")
    return value


Body = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=8000),
    AfterValidator(valid_text),
]
Sequence = Annotated[int, Field(ge=0, le=2**53 - 1)]
Limit = Annotated[int, Query(ge=1, le=100)]


class ChannelInput(Input):
    name: Annotated[Name, AfterValidator(valid_text)]
    project_id: UUID | None = None
    private: StrictBool = False
    membership_ids: Annotated[list[UUID], Field(max_length=50)] = Field(default_factory=list)


class DirectInput(Input):
    membership_id: UUID


class PostInput(Input):
    body: Body
    client_id: UUID
    thread_root_id: UUID | None = None


class EditInput(Input):
    body: Body
    version: Revision


class ReactionInput(Input):
    kind: Literal["like", "celebrate", "thanks"]
    enabled: StrictBool


class ReceiptInput(Input):
    sequence: Sequence


def read_channel(db: Database, scope: ReadScope, channel_id: UUID):
    return chat.authorize(db, scope, channel_id)


def write_channel(db: Database, scope: WriteScope, channel_id: UUID):
    return chat.authorize(db, scope, channel_id)


ReadChannel = Annotated[chat.Scope, Depends(read_channel)]
WriteChannel = Annotated[chat.Scope, Depends(write_channel)]


class Commit:
    def __init__(self, db: Database, request: Request, background: BackgroundTasks):
        self.db = db
        self.hub = request.app.state.chat_hub
        self.background = background

    def __call__(self, event):
        pointer = (event.organization_id, event.id) if event else None
        self.db.commit()
        if pointer:
            self.background.add_task(self.hub.publish, *pointer)


CommitChange = Annotated[Commit, Depends()]


def channel_view(channel, unread=0, name=None):
    return {
        "id": channel.id,
        "kind": channel.kind,
        "name": name or channel.name,
        "private": channel.private,
        "project_id": channel.project_id,
        "unread": unread,
    }


def detail(db, scope):
    peer = chat.peer_id(scope.channel, scope.user)
    name = db.scalar(select(User.name).where(User.id == peer)) if peer else None
    return {
        **channel_view(scope.channel, name=name),
        "can_manage": scope.manage and scope.channel.private,
        "writable": scope.project is None or scope.project.project.archived_at is None,
    }


@router.get("/channels")
def list_channels(db: Database, scope: ReadScope, cursor: UUID | None = None, limit: Limit = 50):
    rows, next_cursor = chat.channels(db, scope, cursor, limit)
    return {
        "items": [channel_view(channel, count, name) for channel, count, name in rows],
        "next_cursor": next_cursor,
    }


@router.post("/channels", status_code=201, dependencies=csrf_protected)
def create_channel(data: ChannelInput, db: Database, scope: WriteScope, finish: CommitChange):
    channel, event = chat.create_channel(db, scope, **data.model_dump())
    result = channel_view(channel)
    finish(event)
    return result


@router.post("/direct", dependencies=csrf_protected)
def start_direct(data: DirectInput, db: Database, scope: WriteScope, finish: CommitChange):
    channel, event = chat.direct(db, scope, data.membership_id)
    result = detail(db, chat.authorize(db, scope, channel.id))
    finish(event)
    return result


@router.get(channel_path)
def channel_details(db: Database, scope: ReadChannel):
    return detail(db, scope)


@router.get(channel_path + "/people")
def channel_people(
    db: Database,
    scope: ReadChannel,
    q: Annotated[str, Query(max_length=120), AfterValidator(valid_text)] = "",
):
    return [
        {"id": row.id, "membership_id": row.membership_id, "name": row.name}
        for row in chat.people(db, scope, query=q.strip())[:50]
    ]


@router.patch(member_path, status_code=204, dependencies=csrf_protected)
def add_member(db: Database, scope: WriteChannel, membership_id: UUID, finish: CommitChange):
    finish(chat.change_member(db, scope, membership_id, True))


@router.delete(member_path, status_code=204, dependencies=csrf_protected)
def remove_member(db: Database, scope: WriteChannel, membership_id: UUID, finish: CommitChange):
    finish(chat.change_member(db, scope, membership_id, False))


@router.get(channel_path + "/messages")
def message_history(
    db: Database,
    scope: ReadChannel,
    before: Annotated[int | None, Query(ge=1, le=2**53 - 1)] = None,
    root: UUID | None = None,
    limit: Limit = 50,
):
    rows, next_before = chat.history(db, scope, root=root, before=before, limit=limit)
    return {"items": chat.serialize(db, scope, rows), "next_before": next_before}


@router.get(message_path)
def message_detail(db: Database, scope: ReadChannel, message_id: UUID):
    return chat.serialize(db, scope, [chat.get_message(db, scope, message_id)])[0]


@router.post(channel_path + "/messages", status_code=201, dependencies=csrf_protected)
def send_message(data: PostInput, db: Database, scope: WriteChannel, finish: CommitChange):
    row, event = chat.create_message(db, scope, data.body, data.client_id, data.thread_root_id)
    result = chat.serialize(db, scope, [row])[0]
    finish(event)
    return result


@router.patch(message_path, dependencies=csrf_protected)
def edit_message(
    data: EditInput, db: Database, scope: WriteChannel, message_id: UUID, finish: CommitChange
):
    row, event = chat.change_message(db, scope, message_id, data.version, data.body)
    result = chat.serialize(db, scope, [row])[0]
    finish(event)
    return result


@router.delete(message_path, dependencies=csrf_protected)
def delete_message(
    db: Database,
    scope: WriteChannel,
    message_id: UUID,
    version: Annotated[int, Query(ge=1, le=2147483647)],
    finish: CommitChange,
):
    row, event = chat.change_message(db, scope, message_id, version, None)
    result = chat.serialize(db, scope, [row])[0]
    finish(event)
    return result


@router.patch(message_path + "/reaction", dependencies=csrf_protected)
def react(
    data: ReactionInput, db: Database, scope: WriteChannel, message_id: UUID, finish: CommitChange
):
    row, event = chat.react(db, scope, message_id, data.kind, data.enabled)
    result = chat.serialize(db, scope, [row])[0]
    finish(event)
    return result


@router.patch(channel_path + "/read", dependencies=csrf_protected)
def mark_read(data: ReceiptInput, db: Database, scope: WriteChannel, finish: CommitChange):
    sequence, event = chat.mark_read(db, scope, data.sequence)
    finish(event)
    return {"sequence": sequence}


@router.get("/notifications")
def notifications(db: Database, scope: ReadScope):
    return [
        {
            "id": notification.id,
            "kind": notification.kind,
            "channel_id": channel.id,
            "message_id": message.id,
            "thread_root_id": message.thread_root_id,
            "author_name": author,
            "channel_name": author if channel.kind == "direct" else channel.name,
            "read_at": notification.read_at,
            "created_at": notification.created_at,
        }
        for notification, channel, message, author in chat.notifications(db, scope)
    ]
