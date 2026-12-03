import re
from collections import defaultdict
from dataclasses import dataclass
from uuid import UUID, uuid4

from sqlalchemy import and_, exists, func, or_, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.domain import organizations, projects
from app.domain.identity import IdentityError
from app.persistence.chat import (
    Channel,
    ChannelMember,
    Mention,
    Message,
    MessageEvent,
    Notification,
    Reaction,
    ReadReceipt,
    Thread,
)
from app.persistence.identity import User, utcnow
from app.persistence.organizations import Membership
from app.persistence.projects import Project, ProjectMember

MENTION = re.compile(
    r"<@([0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12})>"
)


@dataclass(frozen=True)
class Scope:
    workspace: organizations.Scope
    channel: Channel
    project: projects.ProjectScope | None
    manage: bool

    @property
    def user(self):
        return self.workspace.membership.user_id

    def require_writable(self):
        if self.project is not None and self.project.project.archived_at is not None:
            raise IdentityError(
                409, "chat_archived_project", "Archived project conversations are read-only."
            )


def channel_keys(channel: Channel) -> dict:
    return {"organization_id": channel.organization_id, "channel_id": channel.id}


def scoped(model, channel: Channel):
    return (model.organization_id == channel.organization_id, model.channel_id == channel.id)


def visibility(workspace: organizations.Scope):
    actor = workspace.membership.user_id
    project_visible = exists(
        select(Project.id).where(
            Project.id == Channel.project_id,
            projects.visibility(workspace),
        )
    )
    member = exists(
        select(ChannelMember.user_id).where(
            ChannelMember.organization_id == Channel.organization_id,
            ChannelMember.channel_id == Channel.id,
            ChannelMember.user_id == actor,
        )
    )
    return and_(
        Channel.organization_id == workspace.organization.id,
        or_(Channel.project_id.is_(None), project_visible),
        or_(
            and_(Channel.kind == "direct", or_(Channel.dm_a == actor, Channel.dm_b == actor)),
            and_(
                Channel.kind != "direct",
                or_(Channel.private.is_(False), Channel.creator_id == actor, member),
            ),
        ),
    )


def set_channel(db: Session, id: UUID, *, manage: bool = False):
    db.execute(
        text(
            "SELECT set_config('operate.chat_channel_id', :channel, true), "
            "set_config('operate.chat_manage', :manage, true)"
        ),
        {"channel": str(id), "manage": "yes" if manage else ""},
    )


def authorize(db: Session, workspace: organizations.Scope, id: UUID) -> Scope:
    channel = db.scalar(select(Channel).where(Channel.id == id, visibility(workspace)))
    if channel is None:
        raise organizations.missing()
    project = projects.authorize(db, workspace, channel.project_id) if channel.project_id else None
    can_manage = (
        project.access in ("owner", "editor")
        if project
        else workspace.membership.role in ("owner", "manager")
    )
    manage = (
        can_manage
        and channel.creator_id == workspace.membership.user_id
        and channel.kind != "direct"
    )
    set_channel(db, id, manage=manage)
    return Scope(workspace, channel, project, manage)


def membership_users(db: Session, workspace: organizations.Scope, membership_ids: list[UUID]):
    members = dict(
        db.execute(
            select(Membership.id, User.id)
            .join(User, User.id == Membership.user_id)
            .where(
                Membership.organization_id == workspace.organization.id,
                Membership.id.in_(membership_ids),
                User.status == "active",
            )
        ).all()
    )
    if set(membership_ids) != members.keys():
        raise organizations.missing()
    return sorted(set(members.values()))


def eligible(db: Session, workspace: organizations.Scope, project: projects.ProjectScope | None):
    query = (
        select(Membership.id.label("membership_id"), User.id, User.name)
        .join(
            User,
            User.id == Membership.user_id,
        )
        .where(Membership.organization_id == workspace.organization.id, User.status == "active")
    )
    if project:
        assigned = exists(
            select(ProjectMember.membership_id).where(
                ProjectMember.organization_id == workspace.organization.id,
                ProjectMember.project_id == project.project.id,
                ProjectMember.membership_id == Membership.id,
            )
        )
        query = query.where(
            or_(
                Membership.role == "owner",
                assigned,
                Membership.id == project.project.owner_membership_id,
            )
        )
    return query


def people(db: Session, scope: Scope, *, query: str = "", ids: set[UUID] | None = None):
    channel = scope.channel
    rows = eligible(db, scope.workspace, scope.project)
    if channel.kind == "direct":
        rows = rows.where(User.id.in_([channel.dm_a, channel.dm_b]))
    elif channel.private:
        rows = rows.where(
            or_(
                User.id == channel.creator_id,
                exists(
                    select(ChannelMember.user_id).where(
                        *scoped(ChannelMember, channel),
                        ChannelMember.user_id == User.id,
                    )
                ),
            )
        )
    if ids is not None:
        rows = rows.where(User.id.in_(ids))
    if query:
        rows = rows.where(User.name.icontains(query, autoescape=True))
    return db.execute(rows.order_by(User.name, User.id).limit(51)).all()


def add_members(db: Session, channel: Channel, users: list[UUID]):
    if users:
        db.execute(
            insert(ChannelMember)
            .values([{**channel_keys(channel), "user_id": user} for user in users])
            .on_conflict_do_nothing()
        )


def emit(db: Session, channel: Channel, actor: UUID, kind: str, message: UUID | None = None):
    row = MessageEvent(
        id=uuid4(), **channel_keys(channel), actor_id=actor, kind=kind, message_id=message
    )
    db.add(row)
    return row


def create_channel(
    db: Session,
    workspace: organizations.Scope,
    *,
    name: str,
    private: bool,
    project_id: UUID | None,
    membership_ids: list[UUID],
):
    project = projects.authorize(db, workspace, project_id) if project_id else None
    if project:
        project.require("owner", "editor")
    else:
        workspace.require("owner", "manager")
    if membership_ids and not private:
        raise IdentityError(
            422, "chat_invalid_members", "Open channels already include eligible members."
        )
    actor = workspace.membership.user_id
    ids = membership_users(db, workspace, membership_ids)
    allowed = db.execute(eligible(db, workspace, project).where(User.id.in_(ids))).all()
    if len(ids) != len(allowed):
        raise organizations.missing()
    channel = Channel(
        id=uuid4(),
        organization_id=workspace.organization.id,
        project_id=project_id,
        creator_id=actor,
        name=name,
        private=private,
        kind="project" if project else "organization",
    )
    set_channel(db, channel.id, manage=True)
    db.add(channel)
    db.flush()
    if private:
        add_members(db, channel, sorted(set(ids) | {actor}))
    return channel, emit(db, channel, actor, "channel.created")


def direct(db: Session, workspace: organizations.Scope, membership_id: UUID):
    other = membership_users(db, workspace, [membership_id])[0]
    actor = workspace.membership.user_id
    if other == actor:
        raise IdentityError(422, "chat_invalid_recipient", "Choose another workspace member.")
    a, b = sorted((actor, other))
    existing = db.scalar(
        select(Channel).where(
            Channel.organization_id == workspace.organization.id,
            Channel.kind == "direct",
            Channel.dm_a == a,
            Channel.dm_b == b,
        )
    )
    if existing:
        return existing, None
    channel = Channel(
        id=uuid4(),
        organization_id=workspace.organization.id,
        creator_id=actor,
        kind="direct",
        name="Direct message",
        private=True,
        dm_a=a,
        dm_b=b,
    )
    set_channel(db, channel.id, manage=True)
    db.add(channel)
    db.flush()
    add_members(db, channel, [a, b])
    return channel, emit(db, channel, actor, "channel.created")


def change_member(db: Session, scope: Scope, membership_id: UUID, add: bool):
    scope.require_writable()
    if not scope.manage or not scope.channel.private:
        raise organizations.denied()
    user = membership_users(db, scope.workspace, [membership_id])[0]
    if user == scope.channel.creator_id:
        raise organizations.denied()
    if add:
        if not db.execute(
            eligible(db, scope.workspace, scope.project).where(User.id == user)
        ).first():
            raise organizations.missing()
        add_members(db, scope.channel, [user])
    else:
        row = db.get(ChannelMember, (scope.channel.organization_id, scope.channel.id, user))
        if row is None:
            raise organizations.missing()
        db.delete(row)
    return emit(db, scope.channel, scope.user, "channel.members_changed")


def channels(db: Session, workspace: organizations.Scope, cursor: UUID | None, limit: int):
    actor = workspace.membership.user_id
    receipt = (
        select(ReadReceipt.sequence)
        .where(
            ReadReceipt.organization_id == Channel.organization_id,
            ReadReceipt.channel_id == Channel.id,
            ReadReceipt.user_id == actor,
        )
        .correlate(Channel)
        .scalar_subquery()
    )
    unread = (
        select(func.count(Message.id))
        .where(
            Message.organization_id == Channel.organization_id,
            Message.channel_id == Channel.id,
            Message.deleted_at.is_(None),
            Message.author_id != actor,
            Message.sequence > func.coalesce(receipt, 0),
        )
        .correlate(Channel)
        .scalar_subquery()
    )
    rows = select(Channel, unread.label("unread")).where(visibility(workspace)).order_by(Channel.id)
    if cursor is not None:
        rows = rows.where(Channel.id > cursor)
    page = db.execute(rows.limit(limit + 1)).all()
    peers = {peer_id(channel, actor) for channel, _ in page if channel.kind == "direct"}
    names = (
        dict(db.execute(select(User.id, User.name).where(User.id.in_(peers))).all())
        if peers
        else {}
    )
    return [
        (channel, count, names.get(peer_id(channel, actor))) for channel, count in page[:limit]
    ], (page[limit - 1][0].id if len(page) > limit else None)


def peer_id(channel: Channel, actor: UUID) -> UUID | None:
    if channel.kind != "direct":
        return None
    return channel.dm_b if actor == channel.dm_a else channel.dm_a


def get_message(db: Session, scope: Scope, id: UUID) -> Message:
    row = db.scalar(select(Message).where(*scoped(Message, scope.channel), Message.id == id))
    if row is None:
        raise organizations.missing()
    return row


def history(db: Session, scope: Scope, *, root: UUID | None, before: int | None, limit: int):
    if root is not None and get_message(db, scope, root).thread_root_id is not None:
        raise organizations.missing()
    items = select(Message).where(*scoped(Message, scope.channel), Message.thread_root_id == root)
    if before is not None:
        items = items.where(Message.sequence < before)
    rows = list(db.scalars(items.order_by(Message.sequence.desc()).limit(limit + 1)))
    return list(reversed(rows[:limit])), rows[limit - 1].sequence if len(rows) > limit else None


def serialize(db: Session, scope: Scope, rows: list[Message]):
    if not rows:
        return []
    channel = scope.channel
    ids = [row.id for row in rows]
    names = dict(
        db.execute(
            select(User.id, User.name).where(
                User.id.in_({row.author_id for row in rows}),
            )
        ).all()
    )
    mentions = defaultdict(list)
    for message, user, name in db.execute(
        select(Mention.message_id, User.id, User.name)
        .join(User, User.id == Mention.user_id)
        .where(
            *scoped(Mention, channel),
            Mention.message_id.in_(ids),
        )
    ):
        mentions[message].append({"id": user, "name": name})
    reactions = defaultdict(list)
    for message, kind, count, mine in db.execute(
        select(
            Reaction.message_id,
            Reaction.kind,
            func.count(),
            func.bool_or(Reaction.user_id == scope.user),
        )
        .where(*scoped(Reaction, channel), Reaction.message_id.in_(ids))
        .group_by(Reaction.message_id, Reaction.kind)
        .order_by(Reaction.kind)
    ):
        reactions[message].append({"kind": kind, "count": count, "mine": mine})
    replies = dict(
        db.execute(
            select(Message.thread_root_id, func.count())
            .where(
                *scoped(Message, channel),
                Message.thread_root_id.in_(ids),
                Message.deleted_at.is_(None),
            )
            .group_by(Message.thread_root_id)
        ).all()
    )
    peer = peer_id(channel, scope.user)
    seen = db.get(ReadReceipt, (channel.organization_id, channel.id, peer)) if peer else None
    return [
        {
            "id": row.id,
            "author_id": row.author_id,
            "author_name": names[row.author_id],
            "sequence": row.sequence,
            "thread_root_id": row.thread_root_id,
            "body": row.body,
            "version": row.version,
            "created_at": row.created_at,
            "edited_at": row.edited_at,
            "deleted_at": row.deleted_at,
            "mention_users": mentions[row.id],
            "reactions": reactions[row.id] if not row.deleted_at else [],
            "reply_count": replies.get(row.id, 0),
            "seen_by_peer": bool(
                seen and seen.sequence >= row.sequence and row.author_id == scope.user
            ),
        }
        for row in rows
    ]


def parse_mentions(db: Session, scope: Scope, body: str):
    ids = {UUID(value) for value in MENTION.findall(body)}
    if len(ids) > 20 or {row.id for row in people(db, scope, ids=ids)} != ids:
        raise IdentityError(
            422, "chat_invalid_mention", "Mention people who can access this conversation."
        )
    return ids


def mentions_and_notifications(
    db: Session,
    scope: Scope,
    row: Message,
    recipients: set[UUID],
    root: Message | None,
    *,
    initial: bool,
):
    channel = scope.channel
    existing = {
        item.user_id: item
        for item in db.scalars(
            select(Mention).where(
                *scoped(Mention, channel),
                Mention.message_id == row.id,
            )
        )
    }
    for user in existing.keys() - recipients:
        db.delete(existing[user])
    added = recipients - existing.keys()
    for user in added:
        db.add(Mention(**channel_keys(channel), message_id=row.id, user_id=user))
    deliveries = dict.fromkeys(added - {scope.user}, "mention")
    if initial:
        peer = peer_id(channel, scope.user)
        if peer is not None:
            deliveries.setdefault(peer, "direct")
        if root and root.author_id != scope.user and people(db, scope, ids={root.author_id}):
            deliveries.setdefault(root.author_id, "reply")
    if deliveries:
        db.execute(
            insert(Notification)
            .values(
                [
                    {
                        **channel_keys(channel),
                        "id": uuid4(),
                        "message_id": row.id,
                        "user_id": user,
                        "kind": kind,
                    }
                    for user, kind in deliveries.items()
                ]
            )
            .on_conflict_do_nothing()
        )


def create_message(db: Session, scope: Scope, body: str, client_id: UUID, root_id: UUID | None):
    scope.require_writable()
    channel = scope.channel
    existing = db.scalar(
        select(Message).where(
            *scoped(Message, channel),
            Message.author_id == scope.user,
            Message.client_id == client_id,
        )
    )
    if existing:
        return existing, None
    if channel.kind == "direct" and len(people(db, scope)) != 2:
        raise IdentityError(
            409, "chat_recipient_unavailable", "The other participant is unavailable."
        )
    recipients = parse_mentions(db, scope, body)
    root = get_message(db, scope, root_id) if root_id else None
    if root:
        if root.deleted_at is not None or root.thread_root_id is not None:
            raise organizations.missing()
        db.execute(
            insert(Thread).values(**channel_keys(channel), root_id=root.id).on_conflict_do_nothing()
        )
    last = db.scalar(
        select(func.coalesce(func.max(Message.sequence), 0)).where(*scoped(Message, channel))
    )
    row = Message(
        id=uuid4(),
        **channel_keys(channel),
        author_id=scope.user,
        client_id=client_id,
        body=body,
        sequence=last + 1,
        thread_root_id=root_id,
    )
    db.add(row)
    db.flush()
    mentions_and_notifications(db, scope, row, recipients, root, initial=True)
    return row, emit(db, channel, scope.user, "message.created", row.id)


def change_message(db: Session, scope: Scope, id: UUID, version: int, body: str | None):
    scope.require_writable()
    row = get_message(db, scope, id)
    if row.author_id != scope.user:
        raise organizations.denied()
    if row.deleted_at:
        raise organizations.missing()
    projects.check_version(row.version, version)
    row.version += 1
    if body is None:
        row.body = ""
        row.deleted_at = utcnow()
    else:
        row.body = body
        row.edited_at = utcnow()
    recipients = parse_mentions(db, scope, body) if body is not None else set()
    mentions_and_notifications(db, scope, row, recipients, None, initial=False)
    return row, emit(
        db,
        scope.channel,
        scope.user,
        "message.edited" if body is not None else "message.deleted",
        row.id,
    )


def react(db: Session, scope: Scope, id: UUID, kind: str, enabled: bool):
    scope.require_writable()
    row = get_message(db, scope, id)
    if row.deleted_at is not None:
        raise organizations.missing()
    key = (scope.channel.organization_id, scope.channel.id, row.id, scope.user, kind)
    reaction = db.get(Reaction, key)
    if enabled and reaction is None:
        db.add(
            Reaction(**channel_keys(scope.channel), message_id=id, user_id=scope.user, kind=kind)
        )
    elif not enabled and reaction is not None:
        db.delete(reaction)
    else:
        return row, None
    return row, emit(db, scope.channel, scope.user, "message.reaction", id)


def mark_read(db: Session, scope: Scope, sequence: int):
    channel = scope.channel
    last = db.scalar(
        select(func.coalesce(func.max(Message.sequence), 0)).where(*scoped(Message, channel))
    )
    if sequence > last:
        raise IdentityError(
            422, "chat_invalid_receipt", "Only persisted messages can be marked as read."
        )
    row = db.get(ReadReceipt, (channel.organization_id, channel.id, scope.user))
    advanced = sequence > (row.sequence if row else 0)
    if row and advanced:
        row.sequence, row.updated_at = sequence, utcnow()
    elif advanced:
        db.add(ReadReceipt(**channel_keys(channel), user_id=scope.user, sequence=sequence))
    # Reading the conversation clears notifications up to the same watermark.
    notifications = list(
        db.scalars(
            select(Notification)
            .join(
                Message,
                (Message.organization_id == Notification.organization_id)
                & (Message.channel_id == Notification.channel_id)
                & (Message.id == Notification.message_id),
            )
            .where(
                *scoped(Notification, channel),
                Notification.user_id == scope.user,
                Notification.read_at.is_(None),
                Message.sequence <= sequence,
            )
        )
    )
    for notification in notifications:
        notification.read_at = utcnow()
    event = emit(db, channel, scope.user, "channel.read") if advanced or notifications else None
    return max(row.sequence if row else 0, sequence), event


def notifications(db: Session, workspace: organizations.Scope):
    rows = db.execute(
        select(Notification, Channel, Message, User.name)
        .join(
            Channel,
            (Channel.organization_id == Notification.organization_id)
            & (Channel.id == Notification.channel_id),
        )
        .join(
            Message,
            (Message.organization_id == Notification.organization_id)
            & (Message.channel_id == Notification.channel_id)
            & (Message.id == Notification.message_id),
        )
        .join(User, User.id == Message.author_id)
        .where(
            visibility(workspace),
            Notification.user_id == workspace.membership.user_id,
            Message.deleted_at.is_(None),
        )
        .order_by(Notification.created_at.desc(), Notification.id.desc())
        .limit(50)
    )
    return rows.all()
