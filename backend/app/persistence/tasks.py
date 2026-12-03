from datetime import date, datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.persistence.projects import Base

STATUS_VALUES = ("backlog", "todo", "in_progress", "in_review", "done")
TASK_KEYS = ("organization_id", "project_id", "task_id")


def task_fk(*, local_id: str = "task_id") -> ForeignKeyConstraint:
    return ForeignKeyConstraint(
        ["organization_id", "project_id", local_id],
        ["tasks.organization_id", "tasks.project_id", "tasks.id"],
        ondelete="CASCADE",
    )


class Task(Base):
    __tablename__ = "tasks"
    __table_args__ = (
        UniqueConstraint("organization_id", "project_id", "id"),
        ForeignKeyConstraint(
            ["organization_id", "project_id"],
            ["projects.organization_id", "projects.id"],
            ondelete="CASCADE",
        ),
        CheckConstraint("priority IN ('low','normal','high','urgent')", name="ck_tasks_priority"),
        CheckConstraint(f"status IN {STATUS_VALUES}", name="ck_tasks_status"),
        CheckConstraint(
            "completion_percentage BETWEEN 0 AND 100 AND "
            "((status = 'done') = (completion_percentage = 100))",
            name="ck_tasks_completion",
        ),
        CheckConstraint("estimated_minutes BETWEEN 1 AND 100000", name="ck_tasks_effort"),
        CheckConstraint("start_date <= due_date", name="ck_tasks_dates"),
        Index("ix_tasks_project_status", "organization_id", "project_id", "status", "id"),
        Index("ix_tasks_workspace_due", "organization_id", "due_date", "id"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    organization_id: Mapped[UUID]
    project_id: Mapped[UUID]
    title: Mapped[str] = mapped_column(String(120))
    description: Mapped[str] = mapped_column(Text, server_default="")
    priority: Mapped[str] = mapped_column(String(10), server_default="normal")
    status: Mapped[str] = mapped_column(String(12), server_default="backlog")
    estimated_minutes: Mapped[int | None]
    start_date: Mapped[date | None]
    due_date: Mapped[date | None]
    completion_percentage: Mapped[int] = mapped_column(server_default="0")
    version: Mapped[int] = mapped_column(server_default="1")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class TaskAssignee(Base):
    __tablename__ = "task_assignees"
    __table_args__ = (
        task_fk(),
        ForeignKeyConstraint(
            ["organization_id", "project_id", "membership_id"],
            [
                "project_members.organization_id",
                "project_members.project_id",
                "project_members.membership_id",
            ],
            ondelete="CASCADE",
        ),
        Index("ix_task_assignees_member", "organization_id", "membership_id", "project_id"),
    )
    organization_id: Mapped[UUID] = mapped_column(primary_key=True)
    project_id: Mapped[UUID] = mapped_column(primary_key=True)
    task_id: Mapped[UUID] = mapped_column(primary_key=True)
    membership_id: Mapped[UUID] = mapped_column(primary_key=True)


class Subtask(Base):
    __tablename__ = "subtasks"
    __table_args__ = (task_fk(), Index("ix_subtasks_task", *TASK_KEYS, "created_at"))
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    organization_id: Mapped[UUID]
    project_id: Mapped[UUID]
    task_id: Mapped[UUID]
    title: Mapped[str] = mapped_column(String(120))
    completed: Mapped[bool] = mapped_column(server_default="false")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class TaskComment(Base):
    __tablename__ = "task_comments"
    __table_args__ = (task_fk(), Index("ix_task_comments_task", *TASK_KEYS, "created_at"))
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    organization_id: Mapped[UUID]
    project_id: Mapped[UUID]
    task_id: Mapped[UUID]
    author_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    author_name: Mapped[str] = mapped_column(String(120))
    body: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class TaskAttachment(Base):
    __tablename__ = "task_attachments"
    __table_args__ = (
        task_fk(),
        Index("ix_task_attachments_task", *TASK_KEYS),
        CheckConstraint(
            "size BETWEEN 1 AND 5242880 AND size = octet_length(content)",
            name="ck_task_attachments_size",
        ),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    organization_id: Mapped[UUID]
    project_id: Mapped[UUID]
    task_id: Mapped[UUID]
    uploaded_by: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    filename: Mapped[str] = mapped_column(String(180))
    size: Mapped[int]
    content: Mapped[bytes] = mapped_column(LargeBinary, deferred=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class TaskDependency(Base):
    __tablename__ = "task_dependencies"
    __table_args__ = (
        task_fk(),
        task_fk(local_id="prerequisite_id"),
        CheckConstraint("task_id <> prerequisite_id", name="ck_task_dependencies_distinct"),
        Index(
            "ix_task_dependencies_prerequisite", "organization_id", "project_id", "prerequisite_id"
        ),
    )
    organization_id: Mapped[UUID] = mapped_column(primary_key=True)
    project_id: Mapped[UUID] = mapped_column(primary_key=True)
    task_id: Mapped[UUID] = mapped_column(primary_key=True)
    prerequisite_id: Mapped[UUID] = mapped_column(primary_key=True)


class TaskActivity(Base):
    __tablename__ = "task_activity"
    __table_args__ = (task_fk(), Index("ix_task_activity_recent", *TASK_KEYS, "created_at"))
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    organization_id: Mapped[UUID]
    project_id: Mapped[UUID]
    task_id: Mapped[UUID]
    actor_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    actor_name: Mapped[str] = mapped_column(String(120))
    action: Mapped[str] = mapped_column(String(32))
    previous_value: Mapped[str | None] = mapped_column(String(180))
    next_value: Mapped[str | None] = mapped_column(String(180))
    subject_membership_id: Mapped[UUID | None]
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
