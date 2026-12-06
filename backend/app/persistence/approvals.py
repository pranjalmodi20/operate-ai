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
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.persistence.tasks import Base

KEYS = ("organization_id", "approval_id")
REVISION_KEYS = (*KEYS, "revision")


def approval_fk():
    return ForeignKeyConstraint(
        KEYS,
        [
            "approval_requests.organization_id",
            "approval_requests.id",
        ],
        ondelete="CASCADE",
    )


def revision_fk():
    columns = ["organization_id", "approval_id", "revision"]
    return ForeignKeyConstraint(
        columns,
        [f"approval_revisions.{column}" for column in columns],
        ondelete="CASCADE",
    )


class ApprovalRequest(Base):
    __tablename__ = "approval_requests"
    __table_args__ = (
        UniqueConstraint("organization_id", "id", name="uq_approval_workspace_id"),
        CheckConstraint(
            "(project_id IS NULL) = (action_type = 'workspace_plan_publish')",
            name="ck_approval_scope",
        ),
        ForeignKeyConstraint(
            ["organization_id", "project_id"],
            ["projects.organization_id", "projects.id"],
            ondelete="CASCADE",
        ),
        CheckConstraint(
            "status IN ('pending','approved','rejected','changes_requested','expired','cancelled')",
            name="ck_approval_request_status",
        ),
        CheckConstraint("current_revision > 0", name="ck_approval_current_revision"),
        Index("ix_approval_workspace_queue", "organization_id", "created_at", "id"),
        Index("ix_approval_project_queue", "organization_id", "project_id", "status"),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    organization_id: Mapped[UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE")
    )
    project_id: Mapped[UUID | None]
    initiator_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    deferred_execution: Mapped[bool] = mapped_column(server_default="false")
    agent_name: Mapped[str] = mapped_column(String(120))
    action_type: Mapped[str] = mapped_column(String(40))
    target_id: Mapped[UUID]
    status: Mapped[str] = mapped_column(String(24), server_default="pending")
    current_revision: Mapped[int] = mapped_column(server_default="1")
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ApprovalRevision(Base):
    __tablename__ = "approval_revisions"
    __table_args__ = (
        approval_fk(),
        CheckConstraint("revision > 0 AND resource_version > 0", name="ck_approval_revision"),
    )
    organization_id: Mapped[UUID] = mapped_column(primary_key=True)
    approval_id: Mapped[UUID] = mapped_column(primary_key=True)
    revision: Mapped[int] = mapped_column(primary_key=True)
    author_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    payload: Mapped[dict] = mapped_column(JSONB)
    original_state: Mapped[dict] = mapped_column(JSONB)
    reasoning: Mapped[str] = mapped_column(Text)
    evidence: Mapped[list] = mapped_column(JSONB)
    affected_resources: Mapped[list] = mapped_column(JSONB)
    resource_version: Mapped[int]
    policy_version: Mapped[int]
    digest: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ApprovalDecision(Base):
    __tablename__ = "approval_decisions"
    __table_args__ = (
        revision_fk(),
        CheckConstraint(
            "kind IN ('approved','rejected','changes_requested')",
            name="ck_approval_decision_kind",
        ),
    )
    organization_id: Mapped[UUID] = mapped_column(primary_key=True)
    approval_id: Mapped[UUID] = mapped_column(primary_key=True)
    revision: Mapped[int] = mapped_column(primary_key=True)
    reviewer_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    reviewer_name: Mapped[str] = mapped_column(String(120))
    kind: Mapped[str] = mapped_column(String(24))
    digest: Mapped[str] = mapped_column(String(64))
    reason: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ApprovalExecution(Base):
    __tablename__ = "approval_executions"
    __table_args__ = (
        approval_fk(),
        revision_fk(),
        CheckConstraint(
            "status IN ('not_started','executing','executed','failed')",
            name="ck_approval_execution_status",
        ),
        CheckConstraint(
            "(status = 'not_started') = (revision IS NULL)",
            name="ck_approval_execution_revision",
        ),
    )
    organization_id: Mapped[UUID] = mapped_column(primary_key=True)
    approval_id: Mapped[UUID] = mapped_column(primary_key=True)
    revision: Mapped[int | None]
    status: Mapped[str] = mapped_column(String(16), server_default="not_started")
    result: Mapped[dict | None] = mapped_column(JSONB(none_as_null=True))
    error_code: Mapped[str | None] = mapped_column(String(64))
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ApprovalAudit(Base):
    __tablename__ = "approval_audit_logs"
    __table_args__ = (approval_fk(), Index("ix_approval_audit_request", *KEYS, "created_at"))
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    organization_id: Mapped[UUID]
    approval_id: Mapped[UUID]
    actor_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    event: Mapped[str] = mapped_column(String(40))
    revision: Mapped[int]
    code: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
