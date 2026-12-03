"""Closed catalog of proposal schemas, preconditions, and executable domain handlers."""

import hashlib
import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from typing import Annotated, Literal
from uuid import UUID

from pydantic import (
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    StrictBool,
    StringConstraints,
    ValidationError,
    model_validator,
)
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai import planning_schema
from app.domain import organizations, planning, projects, tasks
from app.domain.identity import IdentityError
from app.persistence.identity import User
from app.persistence.planning import PlanningRun
from app.persistence.projects import Milestone, Project
from app.persistence.tasks import Task

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
Description = Annotated[str, StringConstraints(strip_whitespace=True, max_length=5000)]
Priority = Literal["low", "normal", "high", "urgent"]
Status = Literal["backlog", "todo", "in_progress", "in_review", "done"]
ReferenceList = Annotated[list[UUID], Field(max_length=50)]
POLICY_VERSION = 1

# The future agent runtime may invoke these inside its initiating user's scope.
# They never receive an approval token or a general-purpose mutation capability.
READ_ONLY_ACTIONS = frozenset(
    {"read_only_analysis", "risk_detection", "internal_report", "routine_notification"}
)


def iso(value: object) -> date:
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        raise ValueError("Use a calendar date in YYYY-MM-DD format.")
    return date.fromisoformat(value)


CalendarDate = Annotated[date, BeforeValidator(iso)]


class Payload(BaseModel):
    model_config = ConfigDict(extra="forbid")


class TaskDraft(Payload):
    title: Name
    description: Description = ""
    priority: Priority = "normal"
    status: Status = "backlog"
    estimated_minutes: Annotated[int, Field(strict=True, ge=1, le=100000)] | None = None
    start_date: CalendarDate | None = None
    due_date: CalendarDate | None = None
    completion_percentage: Annotated[int, Field(strict=True, ge=0, le=100)] | None = None
    assignee_ids: ReferenceList = Field(default_factory=list)
    dependency_ids: ReferenceList = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_fields(self):
        if self.start_date and self.due_date and self.start_date > self.due_date:
            raise ValueError("Due date precedes start date.")
        unique(self.assignee_ids)
        unique(self.dependency_ids)
        return self

    def fields(self):
        return self.model_dump(exclude={"assignee_ids", "dependency_ids"})


class MilestoneDraft(Payload):
    name: Name
    description: Description = ""
    due_date: CalendarDate
    status: Literal["planned", "in_progress", "completed"] = "planned"


class Plan(Payload):
    tasks: Annotated[list[TaskDraft], Field(max_length=15)] = Field(default_factory=list)
    milestones: Annotated[list[MilestoneDraft], Field(max_length=15)] = Field(default_factory=list)

    @model_validator(mode="after")
    def require_content(self):
        if not self.tasks and not self.milestones:
            raise ValueError("Include at least one task or milestone.")
        return self


class WorkspacePlan(Payload):
    plan: planning_schema.Plan


class Reassign(Payload):
    assignee_ids: ReferenceList

    @model_validator(mode="after")
    def validate_fields(self):
        unique(self.assignee_ids)
        return self


class Deadline(Payload):
    due_date: CalendarDate | None


class TaskPriority(Payload):
    priority: Priority


class Dependencies(Payload):
    dependency_ids: ReferenceList

    @model_validator(mode="after")
    def validate_fields(self):
        unique(self.dependency_ids)
        return self


class Reschedule(Payload):
    start_date: CalendarDate
    deadline: CalendarDate

    @model_validator(mode="after")
    def validate_fields(self):
        if self.start_date > self.deadline:
            raise ValueError("Deadline precedes start date.")
        return self


class Archive(Payload):
    archived: StrictBool


class DeleteResource(Payload):
    pass


class EvidenceInput(Payload):
    kind: Literal["project", "task", "milestone"]
    id: UUID


def unique(ids: list[UUID]):
    if len(set(ids)) != len(ids):
        raise ValueError("Resource IDs must be unique.")


def canonical_digest(value: object) -> str:
    encoded = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode()).hexdigest()


def resource(row: Project | Task | Milestone) -> dict:
    if isinstance(row, Project):
        return {"kind": "project", "id": str(row.id), "label": row.name, "version": row.version}
    if isinstance(row, Task):
        return {"kind": "task", "id": str(row.id), "label": row.title, "version": row.version}
    return {"kind": "milestone", "id": str(row.id), "label": row.name, "version": row.version}


def project_composition(db: Session, project: Project) -> tuple[str, int, int]:
    digest = hashlib.sha256()
    counts = []
    for table in (Task, Milestone):
        query = select(table.id, table.version).where(*tasks.task_scope(table, project))
        if table is Task:
            query = query.where(Task.deleted_at.is_(None))
        count = 0
        for item_id, version in db.execute(
            query.order_by(table.id).execution_options(yield_per=500)
        ):
            digest.update(f"{table.__tablename__}:{item_id}:{version}\n".encode())
            count += 1
        counts.append(count)
    return digest.hexdigest(), counts[0], counts[1]


def task_references(db, project, ids):
    rows = [tasks.get(db, project, task_id) for task_id in sorted(ids)]
    return [resource(row) for row in rows]


def assignee_references(db, project, ids):
    names = tasks.participant_names(db, project, set(ids))
    if set(ids) != names.keys():
        raise IdentityError(
            422, "task_invalid_assignee", "Every assignee must be a project member."
        )
    return [{"kind": "project_member", "id": str(id), "label": names[id]} for id in sorted(ids)]


def draft_resources(db, project, payload: TaskDraft):
    tasks.completion(payload.status, payload.completion_percentage)
    return [
        *assignee_references(db, project, payload.assignee_ids),
        *task_references(db, project, payload.dependency_ids),
    ]


def evidence_resources(db, project, evidence: list[EvidenceInput]):
    results = []
    for ref in evidence:
        if ref.kind == "project":
            if ref.id != project.id:
                raise organizations.missing()
            row = project
        elif ref.kind == "task":
            row = tasks.get(db, project, ref.id)
        else:
            row = projects.milestone_entry(db, project, ref.id)
        results.append(resource(row))
    return results


def task_result(task: Task) -> dict:
    return {"task_id": str(task.id), "version": task.version}


def create_task(db, scope, actor, _target, payload: TaskDraft):
    task = tasks.create(
        db, scope, actor, payload.fields(), payload.assignee_ids, payload.dependency_ids
    )
    return task_result(task)


def publish_plan(db, scope, actor, _target, payload: Plan):
    milestones = [
        projects.create_milestone(db, scope, actor, item.model_dump())
        for item in payload.milestones
    ]
    created_tasks = [create_task(db, scope, actor, None, item) for item in payload.tasks]
    scope.project.version += 1
    db.flush()
    return {
        "task_ids": [task["task_id"] for task in created_tasks],
        "milestone_ids": [str(item.id) for item in milestones],
    }


def reassign(db, scope, actor, target, payload: Reassign):
    if tasks.replace_assignees(db, scope.project, target, actor, payload.assignee_ids):
        tasks.touch(target)
    return task_result(target)


def update_task_field(db, target, actor, field, value):
    if getattr(target, field) != value:
        setattr(target, field, value)
        tasks.touch(target)
        tasks.record(db, target, actor, "task.updated", next_value=target.title)
    return task_result(target)


def change_deadline(db, _scope, actor, target, payload: Deadline):
    return update_task_field(db, target, actor, "due_date", payload.due_date)


def change_priority(db, _scope, actor, target, payload: TaskPriority):
    return update_task_field(db, target, actor, "priority", payload.priority)


def change_dependencies(db, scope, actor, target, payload: Dependencies):
    if tasks.replace_dependencies(db, scope.project, target, actor, payload.dependency_ids):
        tasks.touch(target)
    return task_result(target)


def delete_task(db, scope, actor, target, _payload):
    tasks.delete(db, scope.project, target, actor, target.version)
    return {"task_id": str(target.id), "deleted": True}


def update_project_fields(db, scope, actor, target, changes):
    fields = {key: getattr(target, key) for key in projects.ProjectFields.__annotations__}
    fields.update(changes)
    projects.update_project(db, scope, actor, fields, target.version, None)
    return {"project_id": str(target.id), "version": target.version}


def reschedule(db, scope, actor, target, payload: Reschedule):
    return update_project_fields(db, scope, actor, target, payload.model_dump())


def change_project_priority(db, scope, actor, target, payload: TaskPriority):
    return update_project_fields(db, scope, actor, target, payload.model_dump())


def delete_milestone(db, scope, actor, target, _payload):
    projects.delete_milestone(db, scope, actor, target.id, target.version)
    return {"milestone_id": str(target.id), "deleted": True}


def archive(db, scope, actor, target, payload: Archive):
    projects.archive_project(db, scope, actor, target.version, payload.archived)
    return {"project_id": str(target.id), "archived": target.archived_at is not None}


def publish_workspace_plan(db, workspace, actor, target, payload: WorkspacePlan):
    return planning.publish(db, workspace, actor, target, payload.plan)


Handler = Callable[
    [
        Session,
        projects.ProjectScope | organizations.Scope,
        User,
        Project | Task | Milestone | PlanningRun,
        Payload,
    ],
    dict,
]


@dataclass(frozen=True)
class Policy:
    schema: type[Payload]
    target_kind: Literal["project", "task", "milestone", "planning_draft"]
    consequence: str
    handler: Handler
    owner_only: bool = False
    allow_archived: bool = False

    def require_project(self, scope: projects.ProjectScope):
        roles = ("owner",) if self.owner_only else ("owner", "editor")
        scope.require(*roles, allow_archived=self.allow_archived)


ACTIONS = {
    "workspace_plan_publish": Policy(
        WorkspacePlan,
        "planning_draft",
        "Creates a project, its roster, milestones, tasks, subtasks, and prerequisites.",
        publish_workspace_plan,
    ),
    "project_plan_publish": Policy(
        Plan,
        "project",
        "Publishes all proposed milestones and tasks in one transaction.",
        publish_plan,
    ),
    "task_create": Policy(TaskDraft, "project", "Adds a new task to the project.", create_task),
    "task_reassign": Policy(Reassign, "task", "Replaces the current task assignees.", reassign),
    "task_deadline": Policy(
        Deadline, "task", "Changes the task date shown on the calendar.", change_deadline
    ),
    "task_priority": Policy(
        TaskPriority, "task", "Updates the priority shown on task views.", change_priority
    ),
    "task_dependencies": Policy(
        Dependencies, "task", "Replaces this task’s prerequisites.", change_dependencies
    ),
    "project_reschedule": Policy(
        Reschedule,
        "project",
        "Updates the project start date and deadline.",
        reschedule,
        owner_only=True,
    ),
    "task_delete": Policy(
        DeleteResource,
        "task",
        "Removes the task, its attachments, and its dependency links.",
        delete_task,
    ),
    "project_priority": Policy(
        TaskPriority,
        "project",
        "Changes the project priority.",
        change_project_priority,
        owner_only=True,
    ),
    "milestone_delete": Policy(
        DeleteResource, "milestone", "Removes this milestone from the project.", delete_milestone
    ),
    "project_archive": Policy(
        Archive,
        "project",
        "Changes whether the project is editable and appears in active lists.",
        archive,
        owner_only=True,
        allow_archived=True,
    ),
}


def policy_for(action: str) -> Policy:
    policy = ACTIONS.get(action)
    if policy is None:
        raise IdentityError(
            422, "approval_action_unregistered", "This action is not eligible for review."
        )
    return policy


def approval_required(action: str) -> bool:
    """Classify an action for an already authorized agent capability."""
    if action in READ_ONLY_ACTIONS:
        return False
    policy_for(action)
    return True


def parse(policy: Policy, payload: dict) -> Payload:
    try:
        return policy.schema.model_validate(payload)
    except ValidationError:
        raise IdentityError(
            422, "approval_payload_invalid", "The proposed fields are invalid for this action."
        ) from None


@dataclass(frozen=True)
class Prepared:
    target: Project | Task | Milestone | PlanningRun
    payload: Payload
    original: dict
    affected: list[dict]


def prepare(db: Session, project: Project, policy: Policy, target_id: UUID, data: dict) -> Prepared:
    payload = parse(policy, data)
    if policy.target_kind == "project" and target_id != project.id:
        raise organizations.missing()
    if policy.target_kind == "task":
        target = tasks.get(db, project, target_id)
    elif policy.target_kind == "milestone":
        target = projects.milestone_entry(db, project, target_id)
    else:
        target = project
    affected = [resource(target)]
    original: dict = {"title": affected[0]["label"]}
    if isinstance(payload, Plan):
        fingerprint, task_count, milestone_count = project_composition(db, project)
        original.update(
            task_count=task_count, milestone_count=milestone_count, plan_baseline=fingerprint
        )
        for milestone in payload.milestones:
            projects.validate_milestone_date(project, milestone.due_date)
        for draft in payload.tasks:
            affected.extend(draft_resources(db, project, draft))
    elif isinstance(payload, TaskDraft):
        affected.extend(draft_resources(db, project, payload))
    elif isinstance(payload, Reassign):
        assigned = tasks.assignments(db, target)
        original["assignee_ids"] = [str(id) for id in assigned]
        affected.extend(assignee_references(db, project, set(assigned) | set(payload.assignee_ids)))
    elif isinstance(payload, Deadline):
        if target.start_date and payload.due_date and payload.due_date < target.start_date:
            raise IdentityError(
                422, "approval_payload_invalid", "Due date precedes the task start date."
            )
        original["due_date"] = target.due_date.isoformat() if target.due_date else None
    elif isinstance(payload, TaskPriority):
        original["priority"] = target.priority
    elif isinstance(payload, Dependencies):
        current = tasks.dependencies(db, target)
        original["dependency_ids"] = [str(id) for id, _ in current]
        tasks.validate_dependencies(db, project, target.id, set(payload.dependency_ids))
        affected.extend(
            task_references(db, project, set(payload.dependency_ids) | {id for id, _ in current})
        )
    elif isinstance(payload, Reschedule):
        projects.validate_project_dates(db, project, payload.start_date, payload.deadline)
        original.update(
            start_date=project.start_date.isoformat(), deadline=project.deadline.isoformat()
        )
    elif isinstance(payload, Archive):
        original["archived"] = project.archived_at is not None
    elif isinstance(payload, DeleteResource):
        original.update(status=target.status, deleted=False)
        if isinstance(target, Task):
            original["priority"] = target.priority
            affected.extend(resource(row) for row in tasks.dependents(db, project, target))
        else:
            original["due_date"] = target.due_date.isoformat()
    return Prepared(
        target,
        payload,
        original,
        list({(ref["kind"], ref["id"]): ref for ref in affected}.values()),
    )


def prepare_workspace(db, workspace, policy, target_id, data) -> Prepared:
    payload = parse(policy, data)
    if not isinstance(payload, WorkspacePlan):
        raise organizations.missing()
    run = planning.get(db, workspace, target_id, own=False)
    brief, team, _ = planning.validate_current(db, workspace, run, payload.plan)
    return Prepared(
        run,
        payload,
        {
            "status": "Draft — project does not exist",
            "start_date": brief.start_date.isoformat(),
            "deadline": brief.deadline.isoformat(),
            "team_size": brief.team_size,
        },
        [
            {
                "kind": "project_member",
                "id": str(person.membership_id),
                "label": f"{person.ref} · {person.name}",
            }
            for person in team
        ],
    )


def workspace_evidence(prepared: Prepared) -> list[dict]:
    return [
        {
            "kind": "planning_draft",
            "id": str(prepared.target.id),
            "label": "Validated AI planning draft",
            "version": prepared.target.version,
        }
    ]
