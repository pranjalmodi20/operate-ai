from dataclasses import dataclass
from datetime import date
from typing import TypedDict
from uuid import UUID, uuid4

from sqlalchemy import exists, func, or_, select, text
from sqlalchemy.orm import Session

from app.domain import organizations
from app.domain.identity import IdentityError
from app.persistence.identity import User, utcnow
from app.persistence.organizations import Membership
from app.persistence.projects import Milestone, Project, ProjectActivity, ProjectMember


def visibility(scope: organizations.Scope):
    membership = scope.membership
    if membership.role == "owner":
        return Project.organization_id == scope.organization.id
    return (Project.organization_id == scope.organization.id) & or_(
        Project.owner_membership_id == membership.id,
        exists().where(
            ProjectMember.organization_id == Project.organization_id,
            ProjectMember.project_id == Project.id,
            ProjectMember.membership_id == membership.id,
        ),
    )


def project_rows(
    db: Session,
    scope: organizations.Scope,
    *,
    search,
    status,
    priority,
    archive,
    sort,
    page,
    page_size,
):
    query = (
        select(Project, User.name)
        .join(
            Membership,
            (Membership.organization_id == Project.organization_id)
            & (Membership.id == Project.owner_membership_id),
        )
        .join(User, User.id == Membership.user_id)
        .where(visibility(scope))
    )
    if search:
        query = query.where(
            or_(
                Project.name.icontains(search, autoescape=True),
                Project.description.icontains(search, autoescape=True),
            )
        )
    if status is not None:
        query = query.where(Project.status == status)
    if priority is not None:
        query = query.where(Project.priority == priority)
    if archive != "all":
        query = query.where(
            Project.archived_at.is_not(None)
            if archive == "archived"
            else Project.archived_at.is_(None)
        )
    order = {
        "updated_desc": Project.updated_at.desc(),
        "deadline_asc": Project.deadline.asc(),
        "deadline_desc": Project.deadline.desc(),
        "name_asc": func.lower(Project.name).asc(),
    }[sort]
    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = db.execute(
        query.order_by(order, Project.id).offset((page - 1) * page_size).limit(page_size)
    )
    return [(project, owner) for project, owner in rows], total


def set_scope(db: Session, project_id: UUID, access: str) -> None:
    db.execute(
        text(
            "SELECT set_config('operate.project_id', :id, true), "
            "set_config('operate.project_access', :access, true)"
        ),
        {"id": str(project_id), "access": access},
    )


@dataclass(frozen=True)
class ProjectScope:
    project: Project
    access: str

    def require(self, *roles: str, allow_archived: bool = False) -> None:
        if self.access not in roles:
            raise organizations.denied()
        if self.project.archived_at is not None and not allow_archived:
            raise IdentityError(
                409, "project_archived", "Restore this project before making changes."
            )


def authorize(db: Session, workspace: organizations.Scope, project_id: UUID) -> ProjectScope:
    project = db.scalar(select(Project).where(visibility(workspace), Project.id == project_id))
    if project is None:
        raise organizations.missing()
    if (
        workspace.membership.role == "owner"
        or workspace.membership.id == project.owner_membership_id
    ):
        access = "owner"
    else:
        member = db.get(
            ProjectMember, (project.organization_id, project.id, workspace.membership.id)
        )
        if member is None:
            raise organizations.missing()
        access = member.role
    set_scope(db, project.id, access)
    return ProjectScope(project, access)


def record(db: Session, project: Project, actor: User, action: str, target: str) -> None:
    now = utcnow()
    project.updated_at = now
    db.add(
        ProjectActivity(
            organization_id=project.organization_id,
            project_id=project.id,
            actor_id=actor.id,
            actor_name=actor.name,
            action=action,
            target_name=target,
            occurred_at=now,
        )
    )


def check_version(actual: int, expected: int) -> None:
    if actual != expected:
        raise IdentityError(
            409, "project_version_conflict", "This item changed. Reload before saving."
        )


def project_member_rows(db: Session, project: Project):
    return db.execute(
        select(ProjectMember, User.name, User.email)
        .join(
            Membership,
            (Membership.organization_id == ProjectMember.organization_id)
            & (Membership.id == ProjectMember.membership_id),
        )
        .join(User, User.id == Membership.user_id)
        .where(
            ProjectMember.organization_id == project.organization_id,
            ProjectMember.project_id == project.id,
        )
        .order_by(
            (ProjectMember.membership_id == project.owner_membership_id).desc(),
            User.name,
            ProjectMember.membership_id,
        )
    ).all()


def milestones_for(project: Project):
    return select(Milestone).where(
        Milestone.organization_id == project.organization_id,
        Milestone.project_id == project.id,
    )


def validate_project_dates(db: Session, project: Project, start: date, end: date) -> None:
    if db.scalar(
        milestones_for(project)
        .with_only_columns(Milestone.id)
        .where(or_(Milestone.due_date < start, Milestone.due_date > end))
        .limit(1)
    ):
        raise IdentityError(
            409,
            "milestones_outside_project_dates",
            "Project dates must include existing milestone deadlines.",
        )


def validate_milestone_date(project: Project, due: date) -> None:
    if not project.start_date <= due <= project.deadline:
        raise IdentityError(
            422, "milestone_outside_project_dates", "Choose a date within the project timeline."
        )


def member_entry(db: Session, project: Project, membership_id: UUID) -> ProjectMember | None:
    return db.get(ProjectMember, (project.organization_id, project.id, membership_id))


def milestone_entry(db: Session, project: Project, milestone_id: UUID) -> Milestone:
    milestone = db.scalar(milestones_for(project).where(Milestone.id == milestone_id))
    if milestone is None:
        raise organizations.missing()
    return milestone


class ProjectFields(TypedDict):
    name: str
    description: str
    start_date: date
    deadline: date
    priority: str
    status: str


class MilestoneFields(TypedDict):
    name: str
    description: str
    due_date: date
    status: str


def create_project(
    db: Session, scope: organizations.Scope, actor: User, fields: ProjectFields
) -> Project:
    scope.require("owner", "manager")
    project = Project(
        id=uuid4(),
        organization_id=scope.organization.id,
        owner_membership_id=scope.membership.id,
        **fields,
    )
    set_scope(db, project.id, "owner")
    db.add(project)
    db.flush()
    db.add(
        ProjectMember(
            organization_id=project.organization_id,
            project_id=project.id,
            membership_id=project.owner_membership_id,
            role="editor",
        )
    )
    record(db, project, actor, "project.created", project.name)
    return project


def update_project(
    db: Session,
    scope: ProjectScope,
    actor: User,
    fields: ProjectFields,
    version: int,
    new_owner: UUID | None,
) -> None:
    scope.require("owner")
    project = scope.project
    check_version(project.version, version)
    validate_project_dates(db, project, fields["start_date"], fields["deadline"])
    changes = {key: value for key, value in fields.items() if getattr(project, key) != value}
    for key, value in changes.items():
        setattr(project, key, value)
    transfer = new_owner is not None and new_owner != project.owner_membership_id
    if transfer:
        if member_entry(db, project, new_owner) is None:
            raise IdentityError(
                422,
                "owner_must_be_project_member",
                "Add this person to the project before transferring ownership.",
            )
        _, target = organizations.member_in_scope(db, project.organization_id, new_owner)
        previous = member_entry(db, project, project.owner_membership_id)
        if previous is not None:
            previous.role = "editor"
        project.owner_membership_id = new_owner
        record(db, project, actor, "project.owner_changed", target.name)
    if changes:
        record(db, project, actor, "project.updated", project.name)
    if changes or transfer:
        project.version += 1


def archive_project(
    db: Session, scope: ProjectScope, actor: User, version: int, archived: bool
) -> None:
    scope.require("owner", allow_archived=True)
    project = scope.project
    check_version(project.version, version)
    if archived != (project.archived_at is not None):
        project.archived_at = utcnow() if archived else None
        project.version += 1
        record(
            db,
            project,
            actor,
            "project.archived" if archived else "project.restored",
            project.name,
        )


def save_member(
    db: Session, scope: ProjectScope, actor: User, membership_id: UUID, role: str
) -> User:
    scope.require("owner")
    project = scope.project
    if membership_id == project.owner_membership_id:
        raise organizations.denied()
    _, user = organizations.member_in_scope(db, project.organization_id, membership_id)
    member = member_entry(db, project, membership_id)
    if member is None:
        db.add(
            ProjectMember(
                organization_id=project.organization_id,
                project_id=project.id,
                membership_id=membership_id,
                role=role,
            )
        )
        record(db, project, actor, "member.added", user.name)
    elif member.role != role:
        member.role = role
        record(db, project, actor, "member.role_updated", user.name)
    return user


def remove_member(db: Session, scope: ProjectScope, actor: User, membership_id: UUID) -> None:
    scope.require("owner")
    project = scope.project
    if membership_id == project.owner_membership_id:
        raise organizations.denied()
    member = member_entry(db, project, membership_id)
    if member is None:
        raise organizations.missing()
    _, user = organizations.member_in_scope(db, project.organization_id, membership_id)
    db.delete(member)
    record(db, project, actor, "member.removed", user.name)


def create_milestone(
    db: Session, scope: ProjectScope, actor: User, fields: MilestoneFields
) -> Milestone:
    scope.require("owner", "editor")
    project = scope.project
    validate_milestone_date(project, fields["due_date"])
    milestone = Milestone(organization_id=project.organization_id, project_id=project.id, **fields)
    db.add(milestone)
    record(db, project, actor, "milestone.created", milestone.name)
    return milestone


def update_milestone(
    db: Session,
    scope: ProjectScope,
    actor: User,
    milestone_id: UUID,
    fields: MilestoneFields,
    version: int,
) -> Milestone:
    scope.require("owner", "editor")
    project = scope.project
    milestone = milestone_entry(db, project, milestone_id)
    check_version(milestone.version, version)
    validate_milestone_date(project, fields["due_date"])
    changes = {key: value for key, value in fields.items() if getattr(milestone, key) != value}
    for key, value in changes.items():
        setattr(milestone, key, value)
    if changes:
        milestone.updated_at = utcnow()
        milestone.version += 1
        record(db, project, actor, "milestone.updated", milestone.name)
    return milestone


def delete_milestone(
    db: Session, scope: ProjectScope, actor: User, milestone_id: UUID, version: int
) -> None:
    scope.require("owner", "editor")
    project = scope.project
    milestone = milestone_entry(db, project, milestone_id)
    check_version(milestone.version, version)
    db.delete(milestone)
    record(db, project, actor, "milestone.removed", milestone.name)
