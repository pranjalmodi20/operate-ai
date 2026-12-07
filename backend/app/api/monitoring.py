from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Query
from sqlalchemy import and_, func, select
from sqlalchemy.dialects.postgresql import insert

from app.api.auth import Database, csrf_protected
from app.api.organizations import Actor, ReadScope, WriteScope
from app.api.projects import ReadProject, WriteProject
from app.domain import intelligence, monitoring, organizations, projects
from app.persistence.identity import utcnow
from app.persistence.monitoring import (
    MonitorInsight,
    MonitorJob,
    MonitorNotice,
    MonitorPreference,
    MonitorReceipt,
    MonitorReport,
    MonitorSnapshot,
    MonitorUsage,
)
from app.persistence.projects import Project

router = APIRouter(
    prefix="/api/v1/workspaces/{workspace_id}",
    tags=["Proactive monitoring"],
)

Page = Annotated[int, Query(ge=1, le=1000)]
PAGE_SIZE = 25


def result(query, db, page, transform):
    rows = db.execute(query.offset((page - 1) * PAGE_SIZE).limit(PAGE_SIZE + 1)).all()
    return {
        "items": [transform(row) for row in rows[:PAGE_SIZE]],
        "has_more": len(rows) > PAGE_SIZE,
    }


def can_view_operations(scope, workspace):
    return scope.access == "owner" or (
        scope.access == "editor" and workspace.membership.role == "manager"
    )


def preferences_view(db, scope, workspace, row):
    project = scope.project
    return {
        "preferences": row.options if row else monitoring.Preferences().model_dump(),
        "timezone": row.timezone
        if row
        else monitoring.workspace_timezone(db, project.organization_id),
        "can_edit": scope.access == "owner" and project.archived_at is None,
        "can_view_operations": can_view_operations(scope, workspace),
        "next_daily": row.next_daily if row else None,
        "next_weekly": row.next_weekly if row else None,
    }


@router.get("/projects/{project_id}/monitoring/preferences")
def get_preferences(db: Database, scope: ReadProject, workspace: ReadScope):
    project = scope.project
    return preferences_view(
        db, scope, workspace, db.get(MonitorPreference, (project.organization_id, project.id))
    )


@router.patch("/projects/{project_id}/monitoring/preferences", dependencies=csrf_protected)
def save_preferences(
    data: monitoring.Preferences,
    db: Database,
    scope: WriteProject,
    workspace: WriteScope,
    actor: Actor,
):
    scope.require("owner")
    row = monitoring.configure(db, scope.project, actor, data, utcnow())
    output = preferences_view(db, scope, workspace, row)
    db.commit()
    return output


def insight_view(row):
    return {
        key: getattr(row, key)
        for key in (
            "id",
            "project_id",
            "code",
            "severity",
            "title",
            "explanation",
            "evidence",
            "resources",
            "recommendation",
            "sensitive",
            "created_at",
            "last_seen",
            "resolved_at",
            "approval_id",
        )
    }


@router.get("/projects/{project_id}/monitoring/insights")
def feed(
    db: Database,
    scope: ReadProject,
    page: Page = 1,
    severity: monitoring.Severity | None = None,
    insight_id: UUID | None = None,
):
    query = select(MonitorInsight).where(*intelligence.by_project(MonitorInsight, scope.project))
    if insight_id:
        query = query.where(MonitorInsight.id == insight_id)
    if severity:
        query = query.where(MonitorInsight.severity == severity)
    return result(
        query.order_by(MonitorInsight.created_at.desc(), MonitorInsight.id.desc()),
        db,
        page,
        lambda row: insight_view(row[0]),
    )


@router.get("/projects/{project_id}/monitoring/history")
def history(db: Database, scope: ReadProject, page: Page = 1):
    query = (
        select(MonitorSnapshot)
        .where(*intelligence.by_project(MonitorSnapshot, scope.project))
        .order_by(MonitorSnapshot.captured_at.desc(), MonitorSnapshot.id.desc())
    )
    return result(
        query,
        db,
        page,
        lambda row: {
            "id": row[0].id,
            "captured_at": row[0].captured_at,
            "metrics": row[0].metrics,
        },
    )


def project_join(model):
    return and_(Project.organization_id == model.organization_id, Project.id == model.project_id)


@router.get("/monitoring/reports")
def reports(
    db: Database,
    scope: ReadScope,
    page: Page = 1,
    kind: Literal["daily", "weekly"] | None = None,
    project_id: UUID | None = None,
    report_id: UUID | None = None,
):
    query = (
        select(MonitorReport, Project.name)
        .join(Project, project_join(MonitorReport))
        .where(projects.visibility(scope))
    )
    if project_id:
        projects.authorize(db, scope, project_id)
        query = query.where(MonitorReport.project_id == project_id)
    if kind:
        query = query.where(MonitorReport.kind == kind)
    if report_id:
        query = query.where(MonitorReport.id == report_id)
    return result(
        query.order_by(MonitorReport.created_at.desc(), MonitorReport.id.desc()),
        db,
        page,
        lambda row: {
            "id": row[0].id,
            "kind": row[0].kind,
            "project_id": row[0].project_id,
            "project_name": row[1],
            "period_start": row[0].period_start,
            "period_end": row[0].period_end,
            "created_at": row[0].created_at,
            "content": row[0].content,
        },
    )


def inbox_query(scope, actor):
    return (
        select(MonitorNotice, Project.name, MonitorReceipt.read_at)
        .join(Project, project_join(MonitorNotice))
        .outerjoin(
            MonitorReceipt,
            and_(MonitorReceipt.notice_id == MonitorNotice.id, MonitorReceipt.user_id == actor.id),
        )
        .where(
            projects.visibility(scope),
            func.public.monitor_notice_visible(
                MonitorNotice.organization_id,
                MonitorNotice.project_id,
                MonitorNotice.audience,
                actor.id,
            ),
        )
    )


@router.get("/monitoring/notifications")
def inbox(db: Database, scope: ReadScope, actor: Actor, page: Page = 1):
    query = inbox_query(scope, actor)
    unread = db.scalar(
        select(func.count()).select_from(query.where(MonitorReceipt.read_at.is_(None)).subquery())
    )
    response = result(
        query.order_by(MonitorNotice.created_at.desc(), MonitorNotice.id.desc()),
        db,
        page,
        lambda row: {
            "id": row[0].id,
            "kind": row[0].kind,
            "subject_id": row[0].subject_id,
            "title": row[0].title,
            "project_id": row[0].project_id,
            "project_name": row[1],
            "created_at": row[0].created_at,
            "read_at": row[2],
        },
    )
    return {**response, "unread": unread}


@router.post(
    "/monitoring/notifications/{notice_id}/read", status_code=204, dependencies=csrf_protected
)
def read_notice(notice_id: UUID, db: Database, scope: WriteScope, actor: Actor):
    row = db.scalar(inbox_query(scope, actor).where(MonitorNotice.id == notice_id))
    if row is None:
        raise organizations.missing()
    db.execute(
        insert(MonitorReceipt)
        .values(
            notice_id=row.id,
            user_id=actor.id,
        )
        .on_conflict_do_nothing()
    )
    db.commit()


@router.get("/projects/{project_id}/monitoring/operations")
def operations(db: Database, scope: ReadProject, workspace: ReadScope, page: Page = 1):
    if not can_view_operations(scope, workspace):
        raise organizations.denied()
    project = scope.project
    job_query = select(MonitorJob).where(*intelligence.by_project(MonitorJob, project))
    counts = dict(
        db.execute(
            select(MonitorJob.status, func.count())
            .where(*intelligence.by_project(MonitorJob, project))
            .group_by(MonitorJob.status)
        ).all()
    )
    jobs = result(
        job_query.where(MonitorJob.error.is_not(None)).order_by(
            MonitorJob.updated_at.desc(), MonitorJob.id.desc()
        ),
        db,
        page,
        lambda row: {
            "id": row[0].id,
            "kind": row[0].kind,
            "status": row[0].status,
            "attempts": row[0].attempts,
            "error": row[0].error,
            "updated_at": row[0].updated_at,
        },
    )
    usage_query = select(MonitorUsage).where(*intelligence.by_project(MonitorUsage, project))
    usage = result(
        usage_query.order_by(MonitorUsage.created_at.desc(), MonitorUsage.job_id.desc()),
        db,
        page,
        lambda row: {
            key: getattr(row[0], key)
            for key in (
                "job_id",
                "attempt",
                "provider",
                "model",
                "prompt_version",
                "status",
                "input_tokens",
                "output_tokens",
                "estimated_usd",
                "created_at",
            )
        },
    )
    return {"job_counts": counts, "errors": jobs, "usage": usage}
