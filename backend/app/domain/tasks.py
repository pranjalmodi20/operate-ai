from datetime import date
from typing import TypedDict
from uuid import UUID, uuid4

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.domain import dependency_graph, organizations, projects
from app.domain.identity import IdentityError
from app.persistence.identity import User, utcnow
from app.persistence.organizations import Membership
from app.persistence.projects import Project, ProjectMember
from app.persistence.tasks import (
    Subtask,
    Task,
    TaskActivity,
    TaskAssignee,
    TaskAttachment,
    TaskComment,
    TaskDependency,
)


class TaskFields(TypedDict):
    title: str
    description: str
    priority: str
    status: str
    estimated_minutes: int | None
    start_date: date | None
    due_date: date | None
    completion_percentage: int | None


def task_scope(model, project: Project):
    return (model.organization_id == project.organization_id, model.project_id == project.id)


def for_task(model, task: Task):
    return (
        model.organization_id == task.organization_id,
        model.project_id == task.project_id,
        model.task_id == task.id,
    )


def child_keys(task: Task):
    return {
        "organization_id": task.organization_id,
        "project_id": task.project_id,
        "task_id": task.id,
    }


def get(db: Session, project: Project, task_id: UUID) -> Task:
    task = db.scalar(
        select(Task).where(
            *task_scope(Task, project),
            Task.id == task_id,
            Task.deleted_at.is_(None),
        )
    )
    if task is None:
        raise organizations.missing()
    return task


def child(db: Session, model, task: Task, item_id: UUID):
    item = db.scalar(select(model).where(*for_task(model, task), model.id == item_id))
    if item is None:
        raise organizations.missing()
    return item


def children(db: Session, model, task: Task, limit: int | None = None):
    query = select(model).where(*for_task(model, task))
    if model in (TaskActivity, TaskComment):
        query = query.order_by(model.created_at.desc(), model.id.desc())
    else:
        query = query.order_by(model.created_at, model.id)
    return db.scalars(query.limit(limit)).all()


def list_tasks(
    db: Session,
    scope: organizations.Scope,
    *,
    project: Project | None,
    status: str | None,
    priority: str | None,
    mine: bool,
    due_from: date | None,
    due_to: date | None,
    page: int,
    page_size: int,
):
    query = (
        select(Task, Project.name)
        .join(
            Project,
            (Project.id == Task.project_id) & (Project.organization_id == Task.organization_id),
        )
        .where(
            projects.visibility(scope),
            Task.deleted_at.is_(None),
        )
    )
    if project is not None:
        query = query.where(*task_scope(Task, project))
    else:
        query = query.where(Project.archived_at.is_(None))
    if status is not None:
        query = query.where(Task.status == status)
    if priority is not None:
        query = query.where(Task.priority == priority)
    if mine:
        query = query.where(
            select(TaskAssignee.membership_id)
            .where(
                TaskAssignee.organization_id == Task.organization_id,
                TaskAssignee.project_id == Task.project_id,
                TaskAssignee.task_id == Task.id,
                TaskAssignee.membership_id == scope.membership.id,
            )
            .exists()
        )
    if due_from is not None:
        query = query.where(Task.due_date >= due_from)
    if due_to is not None:
        query = query.where(Task.due_date <= due_to)
    rows = db.execute(
        query.order_by(Task.due_date.asc().nulls_last(), Task.created_at, Task.id)
        .offset((page - 1) * page_size)
        .limit(page_size + 1)
    ).all()
    return rows[:page_size], len(rows) > page_size


def progress(db: Session, project: Project) -> tuple[int, int, int]:
    total, done, average = db.execute(
        select(
            func.count(Task.id),
            func.count(Task.id).filter(Task.status == "done"),
            func.coalesce(func.avg(Task.completion_percentage), 0),
        ).where(*task_scope(Task, project), Task.deleted_at.is_(None))
    ).one()
    return total, done, round(average)


def record(
    db: Session,
    task: Task,
    actor: User,
    action: str,
    *,
    previous: str | None = None,
    next_value: str | None = None,
    subject: UUID | None = None,
):
    db.add(
        TaskActivity(
            **child_keys(task),
            actor_id=actor.id,
            actor_name=actor.name,
            action=action,
            previous_value=previous,
            next_value=next_value,
            subject_membership_id=subject,
        )
    )


def touch(task: Task):
    task.updated_at = utcnow()
    task.version += 1


def completion(status: str, supplied: int | None, task: Task | None = None) -> int:
    if status == "done":
        if supplied is not None and supplied != 100:
            raise IdentityError(422, "task_invalid_completion", "Done tasks are 100% complete.")
        return 100
    if supplied == 100:
        raise IdentityError(422, "task_invalid_completion", "Only Done tasks may be 100% complete.")
    if supplied is not None:
        return supplied
    return task.completion_percentage if task is not None and task.status != "done" else 0


def participant_names(db: Session, project: Project, ids: set[UUID]) -> dict[UUID, str]:
    rows = db.execute(
        select(ProjectMember.membership_id, User.name)
        .join(
            Membership,
            (Membership.organization_id == ProjectMember.organization_id)
            & (Membership.id == ProjectMember.membership_id),
        )
        .join(User, User.id == Membership.user_id)
        .where(
            *task_scope(ProjectMember, project),
            ProjectMember.membership_id.in_(ids),
        )
    )
    return {membership_id: name for membership_id, name in rows}


def replace_assignees(
    db: Session,
    project: Project,
    task: Task,
    actor: User,
    ids: list[UUID],
) -> bool:
    existing = {
        row.membership_id: row
        for row in db.scalars(select(TaskAssignee).where(*for_task(TaskAssignee, task)))
    }
    desired = set(ids)
    names = participant_names(db, project, set(existing) | desired)
    if not desired.issubset(names):
        raise IdentityError(
            422, "task_invalid_assignee", "Every assignee must be a project member."
        )
    for membership_id in sorted(existing.keys() - desired):
        db.delete(existing[membership_id])
        record(
            db,
            task,
            actor,
            "assignee.removed",
            previous=names.get(membership_id),
            subject=membership_id,
        )
    for membership_id in sorted(desired - existing.keys()):
        db.add(TaskAssignee(**child_keys(task), membership_id=membership_id))
        record(
            db,
            task,
            actor,
            "assignee.added",
            next_value=names[membership_id],
            subject=membership_id,
        )
    return existing.keys() != desired


def validate_dependencies(
    db: Session,
    project: Project,
    task_id: UUID,
    desired: set[UUID],
) -> dict[UUID, str]:
    if task_id in desired:
        raise IdentityError(422, "task_dependency_self", "A task cannot depend on itself.")
    titles = dict(
        db.execute(
            select(Task.id, Task.title).where(
                *task_scope(Task, project),
                Task.id.in_(desired),
                Task.deleted_at.is_(None),
            )
        ).all()
    )
    if not desired.issubset(titles):
        raise IdentityError(422, "task_invalid_dependency", "Use active tasks from this project.")

    if desired:
        # Walk prerequisites using UNION to visit each reachable task only once.
        paths = (
            select(Task.id.label("id"))
            .where(
                *task_scope(Task, project),
                Task.id.in_(desired),
            )
            .cte("prerequisites", recursive=True)
        )
        paths = paths.union(
            select(TaskDependency.prerequisite_id)
            .join(
                paths,
                TaskDependency.task_id == paths.c.id,
            )
            .where(*task_scope(TaskDependency, project))
        )
        upstream = db.execute(
            select(TaskDependency.prerequisite_id, TaskDependency.task_id)
            .join(paths, paths.c.id == TaskDependency.task_id)
            .where(*task_scope(TaskDependency, project))
        ).all()
        if dependency_graph.would_cycle(task_id, desired, upstream):
            raise IdentityError(422, "task_dependency_cycle", "This dependency creates a cycle.")
    return titles


def replace_dependencies(
    db: Session,
    project: Project,
    task: Task,
    actor: User,
    ids: list[UUID],
) -> bool:
    desired = set(ids)
    existing = {
        row.prerequisite_id: row
        for row in db.scalars(select(TaskDependency).where(*for_task(TaskDependency, task)))
    }
    if desired == existing.keys():
        return False
    titles = validate_dependencies(db, project, task.id, desired)
    removed_titles = dict(
        db.execute(
            select(Task.id, Task.title).where(
                *task_scope(Task, project),
                Task.id.in_(existing.keys() - desired),
            )
        ).all()
    )
    for item in sorted(existing.keys() - desired):
        db.delete(existing[item])
        record(db, task, actor, "dependency.removed", previous=removed_titles.get(item))
    for item in sorted(desired - existing.keys()):
        db.add(TaskDependency(**child_keys(task), prerequisite_id=item))
        record(db, task, actor, "dependency.added", next_value=titles[item])
    return True


def create(
    db: Session,
    scope: projects.ProjectScope,
    actor: User,
    fields: TaskFields,
    assignees: list[UUID],
    dependencies: list[UUID],
) -> Task:
    scope.require("owner", "editor")
    values = dict(fields)
    values["completion_percentage"] = completion(fields["status"], fields["completion_percentage"])
    task = Task(
        id=uuid4(),
        organization_id=scope.project.organization_id,
        project_id=scope.project.id,
        **values,
    )
    db.add(task)
    db.flush()
    record(db, task, actor, "task.created", next_value=task.title)
    replace_assignees(db, scope.project, task, actor, assignees)
    replace_dependencies(db, scope.project, task, actor, dependencies)
    return task


def set_status(db: Session, task: Task, actor: User, status: str, supplied: int | None) -> bool:
    percent = completion(status, supplied, task)
    changed = task.status != status or task.completion_percentage != percent
    if task.status != status:
        record(db, task, actor, "status.changed", previous=task.status, next_value=status)
    task.status, task.completion_percentage = status, percent
    return changed


def update(
    db: Session,
    project: Project,
    task: Task,
    actor: User,
    fields: TaskFields,
    assignees: list[UUID],
    dependencies: list[UUID],
    version: int,
):
    projects.check_version(task.version, version)
    changed = set_status(db, task, actor, fields["status"], fields["completion_percentage"])
    values = {
        key: value
        for key, value in fields.items()
        if key not in ("status", "completion_percentage") and getattr(task, key) != value
    }
    for key, value in values.items():
        setattr(task, key, value)
    if values:
        record(db, task, actor, "task.updated", next_value=task.title)
    assignment_changed = replace_assignees(db, project, task, actor, assignees)
    dependencies_changed = replace_dependencies(db, project, task, actor, dependencies)
    if changed or values or assignment_changed or dependencies_changed:
        touch(task)


def delete(db: Session, project: Project, task: Task, actor: User, version: int):
    projects.check_version(task.version, version)
    affected = set()
    for edge in db.scalars(
        select(TaskDependency).where(
            *task_scope(TaskDependency, project),
            or_(TaskDependency.task_id == task.id, TaskDependency.prerequisite_id == task.id),
        )
    ):
        if edge.task_id != task.id:
            affected.add(edge.task_id)
        db.delete(edge)
    for dependent_id in sorted(affected):
        dependent = get(db, project, dependent_id)
        touch(dependent)
        record(db, dependent, actor, "dependency.removed", previous=task.title)
    for item in children(db, TaskAttachment, task):
        db.delete(item)
    task.deleted_at = utcnow()
    touch(task)
    record(db, task, actor, "task.deleted", previous=task.title)


def dependency_options(db: Session, project: Project, q: str):
    query = select(Task.id, Task.title).where(*task_scope(Task, project), Task.deleted_at.is_(None))
    if q:
        query = query.where(Task.title.icontains(q, autoescape=True))
    return db.execute(query.order_by(Task.title, Task.id).limit(50)).all()


def assignments(db: Session, task: Task):
    return list(
        db.scalars(
            select(TaskAssignee.membership_id)
            .where(
                *for_task(TaskAssignee, task),
            )
            .order_by(TaskAssignee.membership_id)
        )
    )


def dependents(db: Session, project: Project, task: Task):
    return db.scalars(
        select(Task)
        .join(
            TaskDependency,
            (TaskDependency.organization_id == Task.organization_id)
            & (TaskDependency.project_id == Task.project_id)
            & (TaskDependency.task_id == Task.id),
        )
        .where(
            *task_scope(Task, project),
            Task.deleted_at.is_(None),
            TaskDependency.prerequisite_id == task.id,
        )
        .order_by(Task.id)
    ).all()


def dependencies(db: Session, task: Task):
    return db.execute(
        select(Task.id, Task.title)
        .join(
            TaskDependency,
            (TaskDependency.organization_id == Task.organization_id)
            & (TaskDependency.project_id == Task.project_id)
            & (TaskDependency.prerequisite_id == Task.id),
        )
        .where(
            *for_task(TaskDependency, task),
            Task.deleted_at.is_(None),
        )
        .order_by(Task.title, Task.id)
    ).all()


def save_subtask(
    db: Session, task: Task, actor: User, title: str, completed: bool, subtask_id: UUID | None
):
    if subtask_id is None:
        item = Subtask(**child_keys(task), title=title, completed=completed)
        db.add(item)
        record(db, task, actor, "subtask.added", next_value=title)
    else:
        item = child(db, Subtask, task, subtask_id)
        item.title, item.completed = title, completed
        record(db, task, actor, "subtask.updated", next_value=title)
    return item


def add_comment(db: Session, task: Task, actor: User, body: str):
    item = TaskComment(**child_keys(task), author_id=actor.id, author_name=actor.name, body=body)
    db.add(item)
    record(db, task, actor, "comment.added")
    return item


def add_attachment(db: Session, task: Task, actor: User, filename: str, content: bytes):
    if (
        db.scalar(select(func.count(TaskAttachment.id)).where(*for_task(TaskAttachment, task)))
        >= 10
    ):
        raise IdentityError(409, "task_attachment_limit", "A task can have up to 10 attachments.")
    item = TaskAttachment(
        **child_keys(task),
        uploaded_by=actor.id,
        filename=filename,
        size=len(content),
        content=content,
    )
    db.add(item)
    record(db, task, actor, "attachment.added", next_value=filename)
    return item
