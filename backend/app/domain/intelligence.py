from datetime import date, datetime
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.domain import dependency_graph as graph
from app.persistence.identity import utcnow
from app.persistence.intelligence import DomainEvent, ProjectHealth
from app.persistence.organizations import MemberAvailability, OrganizationSettings
from app.persistence.projects import Milestone, Project
from app.persistence.tasks import Task, TaskAssignee, TaskDependency


def today(db: Session, organization_id: UUID) -> date:
    timezone = db.scalar(
        select(OrganizationSettings.timezone).where(
            OrganizationSettings.organization_id == organization_id,
        )
    )
    return datetime.now(ZoneInfo(timezone or "UTC")).date()


def by_project(model, project: Project):
    return (model.organization_id == project.organization_id, model.project_id == project.id)


def inputs(db: Session, project: Project, *, as_of: date | None = None) -> graph.Inputs:
    task_rows = db.scalars(
        select(Task).where(
            *by_project(Task, project),
            Task.deleted_at.is_(None),
        )
    ).all()
    task_ids = {row.id for row in task_rows}
    assignments: dict[UUID, list[str]] = {row.id: [] for row in task_rows}
    member_ids = set()
    assignment_rows = db.execute(
        select(TaskAssignee.task_id, TaskAssignee.membership_id).where(
            *by_project(TaskAssignee, project),
        )
    )
    for task_id, membership_id in assignment_rows:
        if task_id in task_ids:
            assignments[task_id].append(str(membership_id))
            member_ids.add(membership_id)

    edges = db.execute(
        select(TaskDependency.prerequisite_id, TaskDependency.task_id).where(
            *by_project(TaskDependency, project),
        )
    )
    milestones = db.scalars(
        select(Milestone)
        .where(
            *by_project(Milestone, project),
        )
        .order_by(Milestone.due_date, Milestone.id)
    )
    availability = db.execute(
        select(MemberAvailability.membership_id, MemberAvailability.weekly_hours).where(
            MemberAvailability.organization_id == project.organization_id,
            MemberAvailability.membership_id.in_(member_ids),
        )
    )
    return graph.Inputs(
        project.start_date,
        project.deadline,
        as_of or today(db, project.organization_id),
        [
            graph.Work(
                str(row.id),
                row.title,
                row.status,
                row.estimated_minutes,
                row.completion_percentage,
                row.start_date,
                row.due_date,
                tuple(sorted(assignments[row.id])),
            )
            for row in task_rows
        ],
        [
            (str(source), str(target))
            for source, target in edges
            if source in task_ids and target in task_ids
        ],
        [graph.Milestone(str(row.id), row.name, row.status, row.due_date) for row in milestones],
        {str(id): hours for id, hours in availability},
    )


def cached(db: Session, project: Project) -> dict:
    as_of = today(db, project.organization_id)
    snapshot = db.get(ProjectHealth, (project.organization_id, project.id))
    unprocessed = select(DomainEvent.id).where(
        *by_project(DomainEvent, project),
        DomainEvent.processed_at.is_(None),
    )
    dead = unprocessed.where(DomainEvent.dead_at.is_not(None))
    if snapshot:
        dead = dead.where(DomainEvent.dead_at > snapshot.calculated_at)
    pending, stalled = db.execute(
        select(
            unprocessed.where(DomainEvent.dead_at.is_(None)).exists(),
            dead.exists(),
        )
    ).one()
    valid = (
        snapshot and not pending and not stalled and snapshot.report["as_of"] == as_of.isoformat()
    )
    if valid:
        return {
            **snapshot.report,
            "source": "snapshot",
            "calculated_at": snapshot.calculated_at,
            "refresh_pending": False,
            "worker_failed": False,
        }
    return {
        **graph.analyze(inputs(db, project, as_of=as_of)),
        "source": "live",
        "calculated_at": utcnow(),
        "refresh_pending": pending,
        "worker_failed": stalled,
    }


def acquire_project(db: Session, organization_id: UUID, project_id: UUID) -> None:
    db.execute(
        text("SELECT public.lock_intelligence_project(:organization, :project)"),
        {"organization": organization_id, "project": project_id},
    )


def calculate_event(db: Session, event: DomainEvent) -> None:
    # The broker never supplies a tenant or resource identifier. The row claim is the authority.
    db.execute(
        text(
            "SELECT set_config('operate.organization_id', :organization, true), "
            "set_config('operate.project_id', :project, true)"
        ),
        {"organization": str(event.organization_id), "project": str(event.project_id)},
    )
    acquire_project(db, event.organization_id, event.project_id)
    project = db.scalar(
        select(Project).where(
            Project.organization_id == event.organization_id,
            Project.id == event.project_id,
        )
    )
    if project is None:
        return
    previous = db.get(ProjectHealth, (event.organization_id, event.project_id))
    report = graph.analyze(inputs(db, project))
    now = utcnow()
    old_blocked = set(previous.report["blocked_tasks"]) if previous else set()
    for id in sorted(set(report["blocked_tasks"]) - old_blocked):
        db.add(
            DomainEvent(
                organization_id=event.organization_id,
                project_id=event.project_id,
                event_type="TASK_BLOCKED",
                subject_id=UUID(id),
                processed_at=now,
            )
        )
    if previous is None:
        previous = ProjectHealth(organization_id=event.organization_id, project_id=event.project_id)
        db.add(previous)
    previous.report = report
    previous.calculated_at = now
    previous.last_event_id = event.id
