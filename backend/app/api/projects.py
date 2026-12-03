import re
from datetime import UTC, date, datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response
from pydantic import (
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    PlainSerializer,
    StrictBool,
    StringConstraints,
    model_validator,
)
from sqlalchemy import select

from app.api.auth import Database, Input, Name, csrf_protected
from app.api.organizations import Actor, ReadScope, WriteScope
from app.domain import organizations, projects, tasks
from app.persistence.projects import Milestone, Project, ProjectActivity

router = APIRouter(prefix="/api/v1/workspaces/{workspace_id}/projects", tags=["Projects"])
Priority = Literal["low", "normal", "high", "urgent"]
Status = Literal["planned", "active", "on_hold", "completed"]
Access = Literal["owner", "editor", "viewer"]
MemberRole = Literal["editor", "viewer"]
MilestoneStatus = Literal["planned", "in_progress", "completed"]
Revision = Annotated[int, Field(strict=True, ge=1)]
Description = Annotated[str, StringConstraints(strip_whitespace=True, max_length=5000)]
WireTime = Annotated[
    datetime, PlainSerializer(lambda value: value.astimezone(UTC), when_used="json")
]


def iso_date(value: object) -> date:
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        raise ValueError("Use a date in YYYY-MM-DD format.")
    return date.fromisoformat(value)


CalendarDate = Annotated[date, BeforeValidator(iso_date)]


class ProjectInput(Input):
    name: Name
    description: Description = ""
    start_date: CalendarDate
    deadline: CalendarDate
    priority: Priority = "normal"
    status: Status = "planned"

    @model_validator(mode="after")
    def timelines(self):
        if self.deadline < self.start_date:
            raise ValueError("Deadline must be on or after the start date.")
        return self


class ProjectUpdate(ProjectInput):
    version: Revision
    owner_membership_id: UUID | None = None


class ArchiveInput(Input):
    version: Revision
    archived: StrictBool


class MilestoneInput(Input):
    name: Name
    description: Description = ""
    due_date: CalendarDate
    status: MilestoneStatus = "planned"


class MilestoneUpdate(MilestoneInput):
    version: Revision


class MemberInput(Input):
    role: MemberRole


class ProjectRecord(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    organization_id: UUID
    owner_membership_id: UUID
    name: str
    description: str
    start_date: date
    deadline: date
    priority: Priority
    status: Status
    archived_at: WireTime | None
    version: int
    created_at: WireTime
    updated_at: WireTime


class ProjectView(ProjectRecord):
    owner_name: str


class ProjectPage(BaseModel):
    items: list[ProjectView]
    total: int
    page: int
    page_size: int


class MemberView(BaseModel):
    membership_id: UUID
    name: str
    email: str
    role: Access


class MilestoneView(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    description: str
    due_date: date
    status: MilestoneStatus
    version: int
    created_at: WireTime
    updated_at: WireTime


class ActivityView(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    actor_name: str
    action: str
    target_name: str
    occurred_at: WireTime


class TaskProgress(BaseModel):
    total: int
    completed: int
    percentage: int


class ProjectDetails(ProjectView):
    task_progress: TaskProgress
    access: Access
    members: list[MemberView]
    milestones: list[MilestoneView]
    activity: list[ActivityView]


def read_project(project_id: UUID, db: Database, scope: ReadScope) -> projects.ProjectScope:
    return projects.authorize(db, scope, project_id)


def write_project(project_id: UUID, db: Database, scope: WriteScope) -> projects.ProjectScope:
    return projects.authorize(db, scope, project_id)


ReadProject = Annotated[projects.ProjectScope, Depends(read_project)]
WriteProject = Annotated[projects.ProjectScope, Depends(write_project)]


def view(project: Project, owner: str) -> ProjectView:
    return ProjectView(**ProjectRecord.model_validate(project).model_dump(), owner_name=owner)


def response_view(db: Database, project: Project) -> ProjectView:
    _, owner = organizations.member_in_scope(
        db, project.organization_id, project.owner_membership_id
    )
    return view(project, owner.name)


@router.get("")
def list_projects(
    db: Database,
    scope: ReadScope,
    q: Annotated[str, Query(max_length=120)] = "",
    status: Status | None = None,
    priority: Priority | None = None,
    archive: Literal["active", "archived", "all"] = "active",
    sort: Literal["updated_desc", "deadline_asc", "deadline_desc", "name_asc"] = "updated_desc",
    page: Annotated[int, Query(ge=1, le=10000)] = 1,
    page_size: Annotated[int, Query(ge=1, le=50)] = 10,
) -> ProjectPage:
    rows, total = projects.project_rows(
        db,
        scope,
        search=q.strip(),
        status=status,
        priority=priority,
        archive=archive,
        sort=sort,
        page=page,
        page_size=page_size,
    )
    return ProjectPage(
        items=[view(project, owner) for project, owner in rows],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.post("", status_code=201, dependencies=csrf_protected)
def create_project(
    data: ProjectInput, response: Response, db: Database, scope: WriteScope, actor: Actor
) -> ProjectView:
    project = projects.create_project(db, scope, actor, data.model_dump())
    db.commit()
    response.headers["Location"] = (
        f"/api/v1/workspaces/{project.organization_id}/projects/{project.id}"
    )
    return view(project, actor.name)


@router.get("/{project_id}")
def project_details(db: Database, scope: ReadProject) -> ProjectDetails:
    project = scope.project
    members = [
        MemberView(
            membership_id=member.membership_id,
            name=name,
            email=email,
            role="owner" if member.membership_id == project.owner_membership_id else member.role,
        )
        for member, name, email in projects.project_member_rows(db, project)
    ]
    milestones = db.scalars(
        projects.milestones_for(project).order_by(Milestone.due_date, Milestone.id)
    ).all()
    events = db.scalars(
        select(ProjectActivity)
        .where(
            ProjectActivity.organization_id == project.organization_id,
            ProjectActivity.project_id == project.id,
        )
        .order_by(ProjectActivity.occurred_at.desc(), ProjectActivity.id.desc())
        .limit(25)
    ).all()
    task_total, task_completed, task_percentage = tasks.progress(db, project)
    return ProjectDetails(
        task_progress=TaskProgress(
            total=task_total, completed=task_completed, percentage=task_percentage
        ),
        **response_view(db, project).model_dump(),
        access=scope.access,
        members=members,
        milestones=[MilestoneView.model_validate(item) for item in milestones],
        activity=[ActivityView.model_validate(event) for event in events],
    )


@router.patch("/{project_id}", dependencies=csrf_protected)
def update_project(
    data: ProjectUpdate, db: Database, scope: WriteProject, actor: Actor
) -> ProjectView:
    projects.update_project(
        db,
        scope,
        actor,
        data.model_dump(exclude={"version", "owner_membership_id"}),
        data.version,
        data.owner_membership_id,
    )
    result = response_view(db, scope.project)
    db.commit()
    return result


@router.patch("/{project_id}/archive", dependencies=csrf_protected)
def archive_project(
    data: ArchiveInput, db: Database, scope: WriteProject, actor: Actor
) -> ProjectView:
    projects.archive_project(db, scope, actor, data.version, data.archived)
    result = response_view(db, scope.project)
    db.commit()
    return result


@router.patch("/{project_id}/members/{membership_id}", dependencies=csrf_protected)
def save_member(
    membership_id: UUID, data: MemberInput, db: Database, scope: WriteProject, actor: Actor
) -> MemberView:
    user = projects.save_member(db, scope, actor, membership_id, data.role)
    db.commit()
    return MemberView(membership_id=membership_id, name=user.name, email=user.email, role=data.role)


@router.delete(
    "/{project_id}/members/{membership_id}", status_code=204, dependencies=csrf_protected
)
def remove_member(membership_id: UUID, db: Database, scope: WriteProject, actor: Actor) -> None:
    projects.remove_member(db, scope, actor, membership_id)
    db.commit()


@router.post("/{project_id}/milestones", status_code=201, dependencies=csrf_protected)
def create_milestone(
    data: MilestoneInput, db: Database, scope: WriteProject, actor: Actor
) -> MilestoneView:
    milestone = projects.create_milestone(db, scope, actor, data.model_dump())
    db.commit()
    return MilestoneView.model_validate(milestone)


@router.patch("/{project_id}/milestones/{milestone_id}", dependencies=csrf_protected)
def update_milestone(
    milestone_id: UUID, data: MilestoneUpdate, db: Database, scope: WriteProject, actor: Actor
) -> MilestoneView:
    milestone = projects.update_milestone(
        db, scope, actor, milestone_id, data.model_dump(exclude={"version"}), data.version
    )
    db.commit()
    return MilestoneView.model_validate(milestone)


@router.delete(
    "/{project_id}/milestones/{milestone_id}", status_code=204, dependencies=csrf_protected
)
def delete_milestone(
    milestone_id: UUID,
    db: Database,
    scope: WriteProject,
    actor: Actor,
    version: Annotated[int, Query(ge=1)],
) -> None:
    projects.delete_milestone(db, scope, actor, milestone_id, version)
    db.commit()
