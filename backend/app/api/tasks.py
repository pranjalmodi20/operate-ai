from datetime import date
from pathlib import PurePath
from typing import Annotated, Literal
from urllib.parse import quote
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StringConstraints, model_validator

from app.api.auth import Database, Input, Name, csrf_protected
from app.api.organizations import Actor, ReadScope
from app.api.projects import (
    CalendarDate,
    Description,
    Priority,
    ReadProject,
    Revision,
    WireTime,
    WriteProject,
)
from app.domain import organizations, projects, tasks
from app.domain.identity import IdentityError
from app.persistence.tasks import Subtask, Task, TaskActivity, TaskAttachment, TaskComment

router = APIRouter(prefix="/api/v1/workspaces/{workspace_id}", tags=["Tasks"])
project_path = "/projects/{project_id}/tasks"
task_path = project_path + "/{task_id}"
Status = Literal["backlog", "todo", "in_progress", "in_review", "done"]
Effort = Annotated[int, Field(strict=True, ge=1, le=100000)]
Percent = Annotated[int, Field(strict=True, ge=0, le=100)]
References = Annotated[list[UUID], Field(max_length=50)]
Body = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=5000)]
UploadSize = 5 * 1024 * 1024


class TaskInput(Input):
    title: Name
    description: Description = ""
    priority: Priority = "normal"
    status: Status = "backlog"
    estimated_minutes: Effort | None = None
    start_date: CalendarDate | None = None
    due_date: CalendarDate | None = None
    completion_percentage: Percent | None = None
    assignee_ids: References = Field(default_factory=list)
    dependency_ids: References = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_task(self):
        if self.start_date and self.due_date and self.start_date > self.due_date:
            raise ValueError("Due date must be on or after start date.")
        if len(set(self.assignee_ids)) != len(self.assignee_ids) or len(
            set(self.dependency_ids)
        ) != len(self.dependency_ids):
            raise ValueError("Assignees and dependencies must be unique.")
        return self

    def fields(self):
        return self.model_dump(exclude={"assignee_ids", "dependency_ids", "version"})


class TaskUpdate(TaskInput):
    version: Revision


class StatusInput(Input):
    status: Status
    version: Revision


class DependencyInput(Input):
    prerequisite_id: UUID
    version: Revision


class SubtaskInput(Input):
    title: Name
    completed: StrictBool = False


class CommentInput(Input):
    body: Body


class TaskView(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    project_id: UUID
    title: str
    description: str
    priority: Priority
    status: Status
    estimated_minutes: int | None
    start_date: date | None
    due_date: date | None
    completion_percentage: int
    version: int
    created_at: WireTime
    updated_at: WireTime


class TaskListItem(TaskView):
    project_name: str


class TaskPage(BaseModel):
    items: list[TaskListItem]
    has_more: bool


class SubtaskView(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    title: str
    completed: bool


class CommentView(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    author_name: str
    body: str
    created_at: WireTime


class AttachmentView(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    filename: str
    size: int
    created_at: WireTime


class ActivityView(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    actor_name: str
    action: str
    previous_value: str | None
    next_value: str | None
    subject_membership_id: UUID | None
    created_at: WireTime


class DependencyView(BaseModel):
    id: UUID
    title: str


class TaskDetails(TaskListItem):
    assignee_ids: list[UUID]
    dependencies: list[DependencyView]
    subtasks: list[SubtaskView]
    comments: list[CommentView]
    attachments: list[AttachmentView]
    activity: list[ActivityView]


class TaskFilters:
    def __init__(
        self,
        status: Status | None = None,
        priority: Priority | None = None,
        mine: bool = False,
        due_from: date | None = None,
        due_to: date | None = None,
        page: Annotated[int, Query(ge=1, le=10000)] = 1,
        page_size: Annotated[int, Query(ge=1, le=100)] = 50,
    ):
        if due_from and due_to and due_from > due_to:
            raise IdentityError(422, "task_invalid_dates", "The date range is reversed.")
        self.values = dict(
            status=status,
            priority=priority,
            mine=mine,
            due_from=due_from,
            due_to=due_to,
            page=page,
            page_size=page_size,
        )


Filters = Annotated[TaskFilters, Depends()]


def task_page(db, scope, filters, project=None):
    rows, has_more = tasks.list_tasks(db, scope, project=project, **filters.values)
    return TaskPage(
        items=[
            TaskListItem(**TaskView.model_validate(task).model_dump(), project_name=name)
            for task, name in rows
        ],
        has_more=has_more,
    )


def writable_task(db: Database, scope: WriteProject, task_id: UUID) -> Task:
    scope.require("owner", "editor")
    return tasks.get(db, scope.project, task_id)


TaskToWrite = Annotated[Task, Depends(writable_task)]


@router.get("/tasks")
def workspace_tasks(db: Database, scope: ReadScope, filters: Filters) -> TaskPage:
    return task_page(db, scope, filters)


@router.get(project_path)
def project_tasks(
    db: Database, scope: ReadScope, project: ReadProject, filters: Filters
) -> TaskPage:
    return task_page(db, scope, filters, project.project)


@router.get(project_path + "/dependency-options")
def dependency_options(
    db: Database,
    scope: ReadProject,
    q: Annotated[str, Query(max_length=120)] = "",
) -> list[DependencyView]:
    return [
        DependencyView(id=id, title=title)
        for id, title in tasks.dependency_options(db, scope.project, q.strip())
    ]


@router.post(project_path, status_code=201, dependencies=csrf_protected)
def create_task(
    data: TaskInput,
    response: Response,
    db: Database,
    scope: WriteProject,
    actor: Actor,
) -> TaskView:
    task = tasks.create(db, scope, actor, data.fields(), data.assignee_ids, data.dependency_ids)
    db.commit()
    response.headers["Location"] = (
        f"/api/v1/workspaces/{task.organization_id}/projects/{task.project_id}/tasks/{task.id}"
    )
    return TaskView.model_validate(task)


@router.get(task_path)
def task_details(task_id: UUID, db: Database, scope: ReadProject) -> TaskDetails:
    task = tasks.get(db, scope.project, task_id)
    return TaskDetails(
        **TaskView.model_validate(task).model_dump(),
        project_name=scope.project.name,
        assignee_ids=tasks.assignments(db, task),
        dependencies=[
            DependencyView(id=id, title=title) for id, title in tasks.dependencies(db, task)
        ],
        subtasks=[SubtaskView.model_validate(row) for row in tasks.children(db, Subtask, task)],
        comments=[
            CommentView.model_validate(row) for row in tasks.children(db, TaskComment, task, 50)
        ],
        attachments=[
            AttachmentView.model_validate(row) for row in tasks.children(db, TaskAttachment, task)
        ],
        activity=[
            ActivityView.model_validate(row) for row in tasks.children(db, TaskActivity, task, 50)
        ],
    )


@router.patch(task_path, dependencies=csrf_protected)
def update_task(
    data: TaskUpdate,
    db: Database,
    scope: WriteProject,
    task: TaskToWrite,
    actor: Actor,
) -> TaskView:
    tasks.update(
        db,
        scope.project,
        task,
        actor,
        data.fields(),
        data.assignee_ids,
        data.dependency_ids,
        data.version,
    )
    db.commit()
    return TaskView.model_validate(task)


@router.patch(task_path + "/status", dependencies=csrf_protected)
def update_status(data: StatusInput, db: Database, task: TaskToWrite, actor: Actor) -> TaskView:
    projects.check_version(task.version, data.version)
    if tasks.set_status(db, task, actor, data.status, None):
        tasks.touch(task)
    db.commit()
    return TaskView.model_validate(task)


@router.delete(task_path, status_code=204, dependencies=csrf_protected)
def delete_task(
    db: Database,
    scope: WriteProject,
    task: TaskToWrite,
    actor: Actor,
    version: Annotated[int, Query(ge=1)],
) -> None:
    tasks.delete(db, scope.project, task, actor, version)
    db.commit()


@router.post(task_path + "/dependencies", dependencies=csrf_protected)
def add_dependency(
    data: DependencyInput,
    task: TaskToWrite,
    db: Database,
    scope: WriteProject,
    actor: Actor,
) -> TaskView:
    projects.check_version(task.version, data.version)
    ids = {id for id, _ in tasks.dependencies(db, task)} | {data.prerequisite_id}
    if len(ids) > 50:
        raise IdentityError(
            422, "task_invalid_dependency", "A task can have up to 50 prerequisites."
        )
    if tasks.replace_dependencies(db, scope.project, task, actor, sorted(ids)):
        tasks.touch(task)
    db.commit()
    return TaskView.model_validate(task)


@router.delete(task_path + "/dependencies/{prerequisite_id}", dependencies=csrf_protected)
def remove_dependency(
    prerequisite_id: UUID,
    task: TaskToWrite,
    db: Database,
    scope: WriteProject,
    actor: Actor,
    version: Annotated[int, Query(ge=1)],
) -> TaskView:
    projects.check_version(task.version, version)
    ids = {id for id, _ in tasks.dependencies(db, task)}
    if prerequisite_id not in ids:
        raise organizations.missing()
    tasks.replace_dependencies(db, scope.project, task, actor, sorted(ids - {prerequisite_id}))
    tasks.touch(task)
    db.commit()
    return TaskView.model_validate(task)


@router.post(task_path + "/subtasks", status_code=201, dependencies=csrf_protected)
def create_subtask(
    data: SubtaskInput, db: Database, task: TaskToWrite, actor: Actor
) -> SubtaskView:
    item = tasks.save_subtask(db, task, actor, data.title, data.completed, None)
    db.commit()
    return SubtaskView.model_validate(item)


@router.patch(task_path + "/subtasks/{subtask_id}", dependencies=csrf_protected)
def edit_subtask(
    subtask_id: UUID,
    data: SubtaskInput,
    db: Database,
    task: TaskToWrite,
    actor: Actor,
) -> SubtaskView:
    item = tasks.save_subtask(db, task, actor, data.title, data.completed, subtask_id)
    db.commit()
    return SubtaskView.model_validate(item)


@router.delete(task_path + "/subtasks/{subtask_id}", status_code=204, dependencies=csrf_protected)
def delete_subtask(subtask_id: UUID, db: Database, task: TaskToWrite, actor: Actor) -> None:
    item = tasks.child(db, Subtask, task, subtask_id)
    tasks.record(db, task, actor, "subtask.removed", previous=item.title)
    db.delete(item)
    db.commit()


@router.post(task_path + "/comments", status_code=201, dependencies=csrf_protected)
def create_comment(
    data: CommentInput, db: Database, task: TaskToWrite, actor: Actor
) -> CommentView:
    item = tasks.add_comment(db, task, actor, data.body)
    db.commit()
    return CommentView.model_validate(item)


async def upload_body(request: Request) -> bytes:
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > UploadSize:
            raise IdentityError(413, "task_attachment_size", "Attachments can be up to 5 MiB.")
        data.extend(chunk)
    if not data:
        raise IdentityError(422, "task_attachment_empty", "Choose a non-empty file.")
    return bytes(data)


@router.post(task_path + "/attachments", status_code=201, dependencies=csrf_protected)
def upload_attachment(
    db: Database,
    task: TaskToWrite,
    actor: Actor,
    content: Annotated[bytes, Depends(upload_body)],
    filename: Annotated[str, Query(min_length=1, max_length=180)],
) -> AttachmentView:
    name = filename.strip()
    if (
        not name
        or name in {".", ".."}
        or PurePath(name).name != name
        or any(ord(char) < 32 or ord(char) == 127 or char == "\\" for char in name)
    ):
        raise IdentityError(422, "task_attachment_name", "Use a valid filename.")
    item = tasks.add_attachment(db, task, actor, name, content)
    db.commit()
    return AttachmentView.model_validate(item)


@router.get(task_path + "/attachments/{attachment_id}")
def download_attachment(
    task_id: UUID,
    attachment_id: UUID,
    db: Database,
    scope: ReadProject,
) -> Response:
    item = tasks.child(db, TaskAttachment, tasks.get(db, scope.project, task_id), attachment_id)
    return Response(
        content=item.content,
        media_type="application/octet-stream",
        headers={
            "Content-Disposition": "attachment; filename*=UTF-8''" + quote(item.filename),
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.delete(
    task_path + "/attachments/{attachment_id}",
    status_code=204,
    dependencies=csrf_protected,
)
def delete_attachment(attachment_id: UUID, db: Database, task: TaskToWrite, actor: Actor) -> None:
    item = tasks.child(db, TaskAttachment, task, attachment_id)
    tasks.record(db, task, actor, "attachment.removed", previous=item.filename)
    db.delete(item)
    db.commit()
