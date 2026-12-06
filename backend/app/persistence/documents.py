from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.persistence.chat import Base

SCOPE = ("organization_id", "document_id")


def document_fk():
    return ForeignKeyConstraint(
        SCOPE, ["documents.organization_id", "documents.id"], ondelete="CASCADE"
    )


def version_fk():
    return ForeignKeyConstraint(
        (*SCOPE, "version_id"),
        [
            "document_versions.organization_id",
            "document_versions.document_id",
            "document_versions.id",
        ],
        ondelete="CASCADE",
    )


class Document(Base):
    __tablename__ = "documents"
    __table_args__ = (
        UniqueConstraint("organization_id", "id"),
        ForeignKeyConstraint(
            ["organization_id", "project_id"],
            ["projects.organization_id", "projects.id"],
            ondelete="RESTRICT",
        ),
        Index("ix_documents_collection", "organization_id", "project_id", "id"),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    organization_id: Mapped[UUID] = mapped_column(ForeignKey("organizations.id"))
    project_id: Mapped[UUID | None]
    creator_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"))
    title: Mapped[str] = mapped_column(String(180))
    restricted: Mapped[bool] = mapped_column(server_default="false")
    latest_number: Mapped[int] = mapped_column(server_default="0")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class DocumentVersion(Base):
    __tablename__ = "document_versions"
    __table_args__ = (
        document_fk(),
        UniqueConstraint(*SCOPE, "id"),
        UniqueConstraint(*SCOPE, "number"),
        CheckConstraint("size > 0 AND number > 0"),
        CheckConstraint("kind IN ('pdf','docx','txt','md')"),
        CheckConstraint("status IN ('uploading','queued','ready','failed')"),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    organization_id: Mapped[UUID]
    document_id: Mapped[UUID]
    number: Mapped[int]
    creator_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"))
    filename: Mapped[str] = mapped_column(String(180))
    size: Mapped[int]
    kind: Mapped[str] = mapped_column(String(4))
    checksum: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(12))
    error_code: Mapped[str | None] = mapped_column(String(40))
    uploaded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    @property
    def key(self) -> str:
        return f"documents/{self.organization_id}/{self.id}"


class DocumentGrant(Base):
    __tablename__ = "document_grants"
    __table_args__ = (
        document_fk(),
        ForeignKeyConstraint(
            ["organization_id", "membership_id"],
            ["organization_memberships.organization_id", "organization_memberships.id"],
            ondelete="CASCADE",
        ),
    )
    organization_id: Mapped[UUID] = mapped_column(primary_key=True)
    document_id: Mapped[UUID] = mapped_column(primary_key=True)
    membership_id: Mapped[UUID] = mapped_column(primary_key=True)


class DocumentJob(Base):
    __tablename__ = "document_jobs"
    __table_args__ = (
        version_fk(),
        UniqueConstraint(*SCOPE, "version_id", "kind"),
        CheckConstraint("kind IN ('extract','purge')"),
        CheckConstraint("state IN ('staging','queued','complete','failed')"),
        Index("ix_document_jobs_ready", "state", "available_at", "id"),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    organization_id: Mapped[UUID]
    document_id: Mapped[UUID]
    version_id: Mapped[UUID]
    kind: Mapped[str] = mapped_column(String(8))
    state: Mapped[str] = mapped_column(String(8))
    attempts: Mapped[int] = mapped_column(server_default="0")
    available_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    error_code: Mapped[str | None] = mapped_column(String(40))


class DocumentText(Base):
    __tablename__ = "document_text"
    __table_args__ = (version_fk(),)
    organization_id: Mapped[UUID] = mapped_column(primary_key=True)
    document_id: Mapped[UUID] = mapped_column(primary_key=True)
    version_id: Mapped[UUID] = mapped_column(primary_key=True)
    position: Mapped[int] = mapped_column(primary_key=True)
    source_kind: Mapped[str] = mapped_column(String(12))
    source_number: Mapped[int]
    content: Mapped[str] = mapped_column(Text)


class DocumentEvent(Base):
    __tablename__ = "document_events"
    __table_args__ = (
        document_fk(),
        Index("ix_document_events_tenant", "organization_id", "created_at", "id"),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    organization_id: Mapped[UUID]
    document_id: Mapped[UUID]
    version_id: Mapped[UUID | None]
    kind: Mapped[str] = mapped_column(String(24))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
