from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    LargeBinary,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.persistence.documents import Base

SCOPE = ("organization_id", "meeting_id")


def meeting_fk():
    return ForeignKeyConstraint(
        SCOPE,
        ["meetings.organization_id", "meetings.id"],
        ondelete="CASCADE",
    )


class Meeting(Base):
    __tablename__ = "meetings"
    __table_args__ = (
        UniqueConstraint("organization_id", "id"),
        ForeignKeyConstraint(
            ["organization_id", "project_id"],
            ["projects.organization_id", "projects.id"],
        ),
        Index("ix_meetings_workspace", "organization_id", "id"),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    organization_id: Mapped[UUID] = mapped_column(ForeignKey("organizations.id"))
    project_id: Mapped[UUID | None]
    creator_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"))
    title: Mapped[str] = mapped_column(String(120))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class MeetingParticipant(Base):
    __tablename__ = "meeting_participants"
    __table_args__ = (
        meeting_fk(),
        ForeignKeyConstraint(
            ["organization_id", "membership_id"],
            ["organization_memberships.organization_id", "organization_memberships.id"],
            ondelete="CASCADE",
        ),
    )
    organization_id: Mapped[UUID] = mapped_column(primary_key=True)
    meeting_id: Mapped[UUID] = mapped_column(primary_key=True)
    membership_id: Mapped[UUID] = mapped_column(primary_key=True)


class MeetingTranscript(Base):
    __tablename__ = "meeting_transcripts"
    __table_args__ = (meeting_fk(),)
    organization_id: Mapped[UUID] = mapped_column(primary_key=True)
    meeting_id: Mapped[UUID] = mapped_column(primary_key=True)
    segments: Mapped[list[dict]] = mapped_column(JSONB)
    source: Mapped[str] = mapped_column(String(12))


class MeetingSummary(Base):
    __tablename__ = "meeting_summaries"
    __table_args__ = (meeting_fk(),)
    organization_id: Mapped[UUID] = mapped_column(primary_key=True)
    meeting_id: Mapped[UUID] = mapped_column(primary_key=True)
    report: Mapped[dict] = mapped_column(JSONB)
    model: Mapped[str] = mapped_column(String(100))
    prompt_version: Mapped[str] = mapped_column(String(40))


class MeetingDecision(Base):
    __tablename__ = "meeting_decisions"
    __table_args__ = (meeting_fk(),)
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    organization_id: Mapped[UUID]
    meeting_id: Mapped[UUID]
    content: Mapped[dict] = mapped_column(JSONB)


class MeetingAction(Base):
    __tablename__ = "meeting_actions"
    __table_args__ = (
        meeting_fk(),
        ForeignKeyConstraint(
            ["organization_id", "approval_id"],
            ["approval_requests.organization_id", "approval_requests.id"],
        ),
        UniqueConstraint("organization_id", "approval_id"),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    organization_id: Mapped[UUID]
    meeting_id: Mapped[UUID]
    content: Mapped[dict] = mapped_column(JSONB)
    approval_id: Mapped[UUID | None]


class MeetingJob(Base):
    __tablename__ = "meeting_jobs"
    __table_args__ = (
        meeting_fk(),
        CheckConstraint("state IN ('queued','transcribing','analyzing','ready','failed')"),
        CheckConstraint("source IN ('audio', 'transcript')"),
        Index("ix_meeting_jobs_pending", "state", "available_at", "meeting_id"),
    )
    organization_id: Mapped[UUID] = mapped_column(primary_key=True)
    meeting_id: Mapped[UUID] = mapped_column(primary_key=True)
    source: Mapped[str] = mapped_column(String(12))
    state: Mapped[str] = mapped_column(String(15))
    filename: Mapped[str] = mapped_column(String(180))
    consent_actor: Mapped[UUID] = mapped_column(ForeignKey("users.id"))
    consent_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    recording_consent: Mapped[bool]
    attempts: Mapped[int] = mapped_column(server_default="0")
    available_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    lease: Mapped[UUID | None]
    error_code: Mapped[str | None] = mapped_column(String(40))


class MeetingRecording(Base):
    __tablename__ = "meeting_recordings"
    __table_args__ = (meeting_fk(),)
    organization_id: Mapped[UUID] = mapped_column(primary_key=True)
    meeting_id: Mapped[UUID] = mapped_column(primary_key=True)
    data: Mapped[bytes] = mapped_column(LargeBinary, deferred=True)
