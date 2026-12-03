from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.persistence.intelligence import Base

SCOPE = ("organization_id", "channel_id")


def channel_fk():
    return ForeignKeyConstraint(
        SCOPE, ["chat_channels.organization_id", "chat_channels.id"], ondelete="CASCADE"
    )


def member_fk():
    return ForeignKeyConstraint(
        ["organization_id", "user_id"],
        ["organization_memberships.organization_id", "organization_memberships.user_id"],
        ondelete="CASCADE",
    )


def message_fk(local="message_id"):
    return ForeignKeyConstraint(
        [*SCOPE, local],
        ["chat_messages.organization_id", "chat_messages.channel_id", "chat_messages.id"],
        ondelete="CASCADE",
    )


class Channel(Base):
    __tablename__ = "chat_channels"
    __table_args__ = (
        UniqueConstraint("organization_id", "id"),
        ForeignKeyConstraint(
            ["organization_id", "project_id"],
            ["projects.organization_id", "projects.id"],
            ondelete="CASCADE",
        ),
        CheckConstraint("kind IN ('organization','project','direct')", name="ck_chat_channel_kind"),
        CheckConstraint(
            "(kind = 'project') = (project_id IS NOT NULL)", name="ck_chat_channel_project"
        ),
        CheckConstraint(
            "(kind = 'direct' AND private AND dm_a IS NOT NULL AND dm_b IS NOT NULL "
            "AND dm_a < dm_b)"
            " OR (kind <> 'direct' AND dm_a IS NULL AND dm_b IS NULL)",
            name="ck_chat_direct_pair",
        ),
        Index(
            "uq_chat_direct_pair",
            "organization_id",
            "dm_a",
            "dm_b",
            unique=True,
            postgresql_where=text("kind = 'direct'"),
        ),
        Index("ix_chat_channels_workspace", "organization_id", "created_at", "id"),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    organization_id: Mapped[UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE")
    )
    project_id: Mapped[UUID | None]
    creator_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    kind: Mapped[str] = mapped_column(String(12))
    name: Mapped[str] = mapped_column(String(120))
    private: Mapped[bool] = mapped_column(server_default="false")
    dm_a: Mapped[UUID | None] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    dm_b: Mapped[UUID | None] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ChannelMember(Base):
    __tablename__ = "chat_channel_members"
    __table_args__ = (channel_fk(), member_fk())
    organization_id: Mapped[UUID] = mapped_column(primary_key=True)
    channel_id: Mapped[UUID] = mapped_column(primary_key=True)
    user_id: Mapped[UUID] = mapped_column(primary_key=True)
    joined_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Message(Base):
    __tablename__ = "chat_messages"
    __table_args__ = (
        channel_fk(),
        message_fk("thread_root_id"),
        UniqueConstraint(*SCOPE, "id"),
        UniqueConstraint(*SCOPE, "sequence"),
        UniqueConstraint(*SCOPE, "author_id", "client_id"),
        CheckConstraint("sequence > 0 AND version > 0", name="ck_chat_message_sequence"),
        CheckConstraint("body <> '' OR deleted_at IS NOT NULL", name="ck_chat_message_content"),
        Index("ix_chat_messages_thread", *SCOPE, "thread_root_id", "sequence"),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    organization_id: Mapped[UUID]
    channel_id: Mapped[UUID]
    author_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    client_id: Mapped[UUID]
    sequence: Mapped[int] = mapped_column(BigInteger)
    thread_root_id: Mapped[UUID | None]
    body: Mapped[str] = mapped_column(Text)
    version: Mapped[int] = mapped_column(server_default="1")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    edited_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Thread(Base):
    __tablename__ = "chat_threads"
    __table_args__ = (message_fk("root_id"),)
    organization_id: Mapped[UUID] = mapped_column(primary_key=True)
    channel_id: Mapped[UUID] = mapped_column(primary_key=True)
    root_id: Mapped[UUID] = mapped_column(primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Reaction(Base):
    __tablename__ = "chat_reactions"
    __table_args__ = (
        message_fk(),
        member_fk(),
        CheckConstraint("kind IN ('like','celebrate','thanks')", name="ck_chat_reaction_kind"),
    )
    organization_id: Mapped[UUID] = mapped_column(primary_key=True)
    channel_id: Mapped[UUID] = mapped_column(primary_key=True)
    message_id: Mapped[UUID] = mapped_column(primary_key=True)
    user_id: Mapped[UUID] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(12), primary_key=True)


class ReadReceipt(Base):
    __tablename__ = "chat_read_receipts"
    __table_args__ = (
        channel_fk(),
        member_fk(),
        CheckConstraint("sequence >= 0", name="ck_chat_read_receipt_sequence"),
    )
    organization_id: Mapped[UUID] = mapped_column(primary_key=True)
    channel_id: Mapped[UUID] = mapped_column(primary_key=True)
    user_id: Mapped[UUID] = mapped_column(primary_key=True)
    sequence: Mapped[int] = mapped_column(BigInteger)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Mention(Base):
    __tablename__ = "chat_mentions"
    __table_args__ = (message_fk(),)
    organization_id: Mapped[UUID] = mapped_column(primary_key=True)
    channel_id: Mapped[UUID] = mapped_column(primary_key=True)
    message_id: Mapped[UUID] = mapped_column(primary_key=True)
    user_id: Mapped[UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), primary_key=True
    )


class Notification(Base):
    __tablename__ = "chat_notifications"
    __table_args__ = (
        message_fk(),
        member_fk(),
        UniqueConstraint(*SCOPE, "message_id", "user_id"),
        CheckConstraint("kind IN ('mention','direct','reply')", name="ck_chat_notification_kind"),
        Index("ix_chat_notifications_inbox", "organization_id", "user_id", "created_at", "id"),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    organization_id: Mapped[UUID]
    channel_id: Mapped[UUID]
    message_id: Mapped[UUID]
    user_id: Mapped[UUID]
    kind: Mapped[str] = mapped_column(String(10))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class MessageEvent(Base):
    __tablename__ = "chat_events"
    __table_args__ = (
        channel_fk(),
        Index("ix_chat_events_tenant", "organization_id", "created_at", "id"),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    organization_id: Mapped[UUID]
    channel_id: Mapped[UUID]
    message_id: Mapped[UUID | None]
    actor_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    kind: Mapped[str] = mapped_column(String(32))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
