import json
from dataclasses import replace
from datetime import timedelta
from typing import Literal
from uuid import uuid4
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, ValidationError
from sqlalchemy import or_, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.ai.providers import ProviderError, configured_provider
from app.core.logging import logger
from app.domain import agents, approvals, intelligence, monitoring, projects
from app.domain.action_policy import EvidenceInput
from app.domain.identity import IdentityError
from app.persistence.identity import utcnow
from app.persistence.monitoring import (
    MonitorInsight,
    MonitorJob,
    MonitorNotice,
    MonitorPreference,
    MonitorReport,
    MonitorSnapshot,
    MonitorUsage,
)
from app.persistence.projects import Project

MAX_ATTEMPTS = 5
LEASE_SECONDS = 120
PROMPT_VERSION = "project-brief-v1"


def enqueue(db, org, project, kind, key, now, **values):
    db.execute(
        insert(MonitorJob)
        .values(
            organization_id=org,
            project_id=project,
            kind=kind,
            key=key,
            available_at=now,
            **values,
        )
        .on_conflict_do_nothing(index_elements=["organization_id", "project_id", "kind", "key"])
    )


def schedule(engine, now, limit=50):
    with Session(engine) as db, db.begin():
        rows = db.scalars(
            select(MonitorPreference)
            .where(or_(MonitorPreference.next_daily <= now, MonitorPreference.next_weekly <= now))
            .order_by(MonitorPreference.next_daily, MonitorPreference.next_weekly)
            .with_for_update(skip_locked=True)
            .limit(limit)
        ).all()
        for row in rows:
            options = monitoring.Preferences.model_validate(row.options)
            for kind, attribute, weekday in (
                ("daily", "next_daily", None),
                ("weekly", "next_weekly", options.weekday),
            ):
                due = getattr(row, attribute)
                if due is None or due > now:
                    continue
                local_clock = now.astimezone(ZoneInfo(row.timezone))
                local = local_clock.date() - timedelta(days=int(local_clock.hour < options.hour))
                if weekday is not None:
                    local -= timedelta(days=(local.weekday() - weekday) % 7)
                enqueue(
                    db,
                    row.organization_id,
                    row.project_id,
                    kind,
                    local.isoformat(),
                    now,
                    slot=local,
                )
                setattr(
                    row, attribute, monitoring.next_slot(now, row.timezone, options.hour, weekday)
                )
        return len(rows)


def claim(engine, now):
    with Session(engine) as db, db.begin():
        row = db.scalar(
            select(MonitorJob)
            .where(
                MonitorJob.status.in_(("queued", "running")),
                MonitorJob.available_at <= now,
            )
            .order_by(MonitorJob.available_at, MonitorJob.id)
            .limit(1)
            .with_for_update(skip_locked=True)
        )
        if row is None:
            return None
        row.updated_at = now
        if row.attempts >= MAX_ATTEMPTS:
            row.status, row.error, row.lease = "failed", "retry_exhausted", None
            logger.warning("monitoring_retry_exhausted", extra={"job_id": str(row.id)})
            return None
        row.attempts += 1
        row.status = "running"
        row.lease = uuid4()
        row.available_at = now + timedelta(seconds=LEASE_SECONDS)
        return row.id, row.lease, row.organization_id, row.project_id, row.kind, row.subject_id


def notice(db, project, options, kind, subject, title, now):
    if options.audience != "none":
        db.add(
            MonitorNotice(
                organization_id=project.organization_id,
                project_id=project.id,
                audience=options.audience,
                kind=kind,
                subject_id=subject,
                title=title,
                created_at=now,
            )
        )


def save_findings(db, project, options, findings, now):
    existing = {
        row.fingerprint: row
        for row in db.scalars(
            select(MonitorInsight).where(
                *intelligence.by_project(MonitorInsight, project),
                or_(
                    MonitorInsight.resolved_at.is_(None),
                    MonitorInsight.fingerprint.in_([item.fingerprint for item in findings]),
                ),
            )
        )
    }
    for finding in findings:
        row = existing.pop(finding.fingerprint, None)
        if row is None:
            row = MonitorInsight(
                id=uuid4(),
                organization_id=project.organization_id,
                project_id=project.id,
                fingerprint=finding.fingerprint,
                code=finding.code,
                created_at=now,
            )
            db.add(row)
        row.severity = finding.severity
        row.title = finding.title
        row.explanation = finding.explanation
        row.evidence, row.resources = finding.evidence, finding.resources
        row.recommendation, row.sensitive = finding.recommendation, finding.sensitive
        row.last_seen, row.resolved_at = now, None
        last_sent = row.notified_at
        if (
            options.audience != "none"
            and monitoring.SEVERITY[row.severity] >= monitoring.SEVERITY[options.minimum_severity]
            and (last_sent is None or now - last_sent >= timedelta(hours=options.cooldown_hours))
        ):
            notice(
                db,
                project,
                options,
                "risk" if finding.persistent else "update",
                row.id,
                row.title,
                now,
            )
            row.notified_at = now
        if finding.sensitive and options.auto_propose and row.approval_id is None:
            enqueue(
                db,
                project.organization_id,
                project.id,
                "proposal",
                str(row.id),
                now,
                subject_id=row.id,
            )
    for row in existing.values():
        if row.resolved_at is None:
            row.resolved_at = now


def summarize(metrics, emphasis="delivery"):
    statements = {
        "delivery": f"{metrics['completed_tasks']} of {metrics['total_tasks']} tasks complete.",
        "schedule": f"{len(metrics['blocked_tasks'])} tasks blocked.",
        "reviews": f"{metrics['unresolved_approvals']} approvals unresolved.",
    }
    return " ".join(
        [
            statements[emphasis],
            *(statement for key, statement in statements.items() if key != emphasis),
        ]
    )


def report(db, job, project, preference, options, metrics, findings, now):
    day = job.slot
    start = day - timedelta(days=6) if job.kind == "weekly" else day
    first = db.scalar(
        select(MonitorSnapshot)
        .where(
            *intelligence.by_project(MonitorSnapshot, project),
            MonitorSnapshot.metrics["as_of"].astext >= start.isoformat(),
            MonitorSnapshot.metrics["as_of"].astext <= day.isoformat(),
            MonitorSnapshot.id != job.id,
        )
        .order_by(MonitorSnapshot.captured_at)
        .limit(1)
    )
    ranked = sorted(
        findings,
        key=lambda item: (-monitoring.SEVERITY[item.severity], item.code, item.fingerprint),
    )
    highlights = [
        {
            "code": item.code,
            "severity": item.severity,
            "title": item.title,
            "evidence": item.evidence,
            "resources": item.resources,
            "recommendation": item.recommendation,
            "sensitive": item.sensitive,
        }
        for item in ranked[:8]
    ]
    content = {
        "metrics": metrics,
        "highlights": highlights,
        "progress_delta": metrics["progress"] - first.metrics["progress"] if first else None,
        "resources": monitoring.refs("project", [project.id]),
        "severity": highlights[0]["severity"] if highlights else "info",
        "timezone": preference.timezone,
        "summary": summarize(metrics),
        "summary_mode": "deterministic",
    }
    db.add(
        MonitorReport(
            id=job.id,
            organization_id=project.organization_id,
            project_id=project.id,
            kind=job.kind,
            period_start=start,
            period_end=day,
            content=content,
            created_at=now,
        )
    )
    notice(
        db,
        project,
        options,
        job.kind,
        job.id,
        "Daily project brief" if job.kind == "daily" else "Weekly project report",
        now,
    )
    return content


def complete_analysis(db, job, project, preference, options, now):
    previous = monitoring.latest(db, project)
    if previous and previous.captured_at >= now:
        now = previous.captured_at + timedelta(microseconds=1)
    metrics, findings = monitoring.analyze(db, project, now, preference.timezone)
    if not options.auto_propose:
        findings = [
            replace(item, sensitive=False, recommendation="Review the unfinished prerequisites.")
            if item.sensitive
            else item
            for item in findings
        ]
    if previous:
        findings += monitoring.changes(project, previous.metrics, metrics, previous.id)
    save_findings(db, project, options, findings, now)
    if job.kind in ("daily", "weekly") or not previous or previous.metrics != metrics:
        db.add(
            MonitorSnapshot(
                id=job.id,
                organization_id=project.organization_id,
                project_id=project.id,
                captured_at=now,
                metrics=metrics,
            )
        )
        db.flush()
    if job.kind in ("daily", "weekly"):
        return report(db, job, project, preference, options, metrics, findings, now)
    return None


def bind_worker(db, org, project):
    # Queue metadata is loaded from the database, never from a broker-supplied tenant ID.
    db.execute(
        text(
            "SELECT set_config('operate.organization_id', :org, true), "
            "set_config('operate.project_id', :project, true)"
        ),
        {"org": str(org), "project": str(project)},
    )


def process_analysis(engine, claim_data, now):
    id, lease, org, project_id, kind, _ = claim_data
    with Session(engine) as db, db.begin():
        bind_worker(db, org, project_id)
        intelligence.acquire_project(db, org, project_id)
        job = db.get(MonitorJob, id, with_for_update=True)
        if job.lease != lease:
            return None
        project = db.get(Project, project_id)
        preference = db.get(MonitorPreference, (org, project_id))
        options = monitoring.Preferences.model_validate(preference.options) if preference else None
        allowed = (
            options
            and options.enabled
            and (kind == "baseline" or getattr(options, "events" if kind == "event" else kind))
        )
        finished = None
        if project and project.organization_id == org and project.archived_at is None and allowed:
            finished = complete_analysis(db, job, project, preference, options, now)
        job.status, job.lease, job.error, job.updated_at = "done", None, None, now
        if finished and options.ai_summaries and finished["highlights"]:
            return finished, job.attempts
    return None


def propose(business, org, project_id, actor_id, subject_id):
    # A narrow business transaction revalidates the current human delegation and live evidence.
    with Session(business) as db, db.begin():
        workspace, actor = agents.authorize(db, org, actor_id, write=True)
        intelligence.acquire_project(db, org, project_id)
        scope = projects.authorize(db, workspace, project_id)
        scope.require("owner")
        pref = db.get(MonitorPreference, (org, project_id))
        if pref is None or pref.configured_by != actor_id:
            return
        options = monitoring.Preferences.model_validate(pref.options)
        if not options.enabled or not options.auto_propose:
            return
        row = db.scalar(
            select(MonitorInsight).where(
                *intelligence.by_project(MonitorInsight, scope.project),
                MonitorInsight.id == subject_id,
            )
        )
        if row is None or row.resolved_at or row.approval_id or not row.sensitive:
            return
        _, live = monitoring.analyze(db, scope.project, utcnow(), pref.timezone)
        current = next((item for item in live if item.fingerprint == row.fingerprint), None)
        if current is None:
            return
        evidence = [EvidenceInput.model_validate(item) for item in current.resources[:5]]
        request = approvals.submit(
            db,
            scope,
            actor,
            agent_name="Proactive Project Monitor",
            action_type="task_create",
            target_id=project_id,
            payload={
                "title": "Investigate a blocked task",
                "description": "Review the cited prerequisites and agree on recovery steps.",
            },
            reasoning="An unfinished prerequisite is blocking work. Review the proposed follow-up.",
            evidence=evidence,
            expires_in_minutes=1440,
        )
        row.approval_id = request.id
        db.flush()


def process_proposal(engine, business, claim_data, now):
    id, lease, org, project, _, subject = claim_data
    with Session(engine) as db:
        pref = db.get(MonitorPreference, (org, project))
        actor = pref.configured_by if pref else None
    error = None
    if actor:
        try:
            propose(business, org, project, actor, subject)
        except IdentityError as exc:
            if exc.status not in (403, 404, 409):
                raise
            error = "proposal_no_longer_authorized" if exc.status != 409 else "proposal_conflict"
    with Session(engine) as db, db.begin():
        job = db.get(MonitorJob, id, with_for_update=True)
        if job.lease == lease:
            job.status, job.lease, job.error, job.updated_at = (
                "failed" if error else "done",
                None,
                error,
                now,
            )


class Selection(BaseModel):
    model_config = ConfigDict(extra="forbid")
    emphasis: Literal["delivery", "schedule", "reviews"]
    highlight: int


class ReportSelection(BaseModel):
    model_config = ConfigDict(extra="forbid")
    selection: Selection


def enrich(engine, claim_data, result, settings, provider=None):
    id, _, org, project, _, _ = claim_data
    report_content, attempt = result
    # Reserve the single provider attempt durably before making a billable call.
    with Session(engine) as db, db.begin():
        bind_worker(db, org, project)
        pref = db.get(MonitorPreference, (org, project))
        if pref is None or not (pref.options["enabled"] and pref.options["ai_summaries"]):
            return
        db.add(
            MonitorUsage(
                job_id=id,
                attempt=attempt,
                organization_id=org,
                project_id=project,
                provider=settings.ai_provider or "unconfigured",
                model=settings.ai_model or "",
                prompt_version=PROMPT_VERSION,
                status="reserved",
            )
        )
    metrics = report_content["metrics"]
    tokens = choice = None
    status = "completed"
    try:
        provider = provider or configured_provider(
            settings,
            schema_model=ReportSelection,
            schema_name="monitoring_highlight",
            instructions=(
                "Choose a report emphasis and one zero-based index from the verified highlights."
            ),
        )
        evidence = {
            "facts": {
                "completed": metrics["completed_tasks"],
                "total": metrics["total_tasks"],
                "blocked": len(metrics["blocked_tasks"]),
                "approvals": metrics["unresolved_approvals"],
                "forecast": metrics["estimated_completion_date"],
            },
            "candidates": [
                {"code": item["code"], "severity": item["severity"]}
                for item in report_content["highlights"]
            ],
        }
        reply = provider.generate(json.dumps(evidence), timeout=10, max_tokens=256)
        tokens = reply.usage
        choice = ReportSelection.model_validate_json(reply.text).selection
        if not 0 <= choice.highlight < len(report_content["highlights"]):
            raise ValueError("Unknown highlight")
    except ProviderError as exc:
        tokens = exc.usage
        status = exc.code
    except (ValidationError, ValueError):
        status = "monitoring_invalid_output"
    with Session(engine) as db, db.begin():
        bind_worker(db, org, project)
        usage = db.get(MonitorUsage, (id, attempt))
        usage.status = status
        if tokens:
            usage.input_tokens, usage.output_tokens = tokens.input, tokens.output
            rate_in, rate_out = (
                settings.ai_input_usd_per_million,
                settings.ai_output_usd_per_million,
            )
            if rate_in is not None and rate_out is not None:
                usage.estimated_usd = (
                    rate_in * tokens.input + rate_out * tokens.output
                ) / 1_000_000
        if status == "completed":
            row = db.get(MonitorReport, id)
            item = report_content["highlights"][choice.highlight]
            row.content = {
                **report_content,
                "summary_mode": "ai_prioritized",
                "summary": summarize(metrics, choice.emphasis),
                "recommended_highlight": choice.highlight,
                "recommendation": item["recommendation"],
            }
        elif status != "planner_provider_configuration":
            logger.warning("monitoring_summary_fallback", extra={"job_id": str(id), "code": status})


def process_one(engine, business, settings, *, now=None, provider=None):
    now = now or utcnow()
    claim_data = claim(engine, now)
    if claim_data is None:
        return False
    id, lease, _, _, kind, _ = claim_data
    result = None
    try:
        if kind == "proposal":
            process_proposal(engine, business, claim_data, now)
        else:
            result = process_analysis(engine, claim_data, now)
    except Exception as exc:
        with Session(engine) as db, db.begin():
            row = db.get(MonitorJob, id, with_for_update=True)
            if row.lease == lease:
                row.status = "failed" if row.attempts >= MAX_ATTEMPTS else "queued"
                row.error = "retry_exhausted" if row.status == "failed" else "monitoring_job_failed"
                row.lease = None
                row.updated_at = now
                row.available_at = now + timedelta(seconds=min(300, 4**row.attempts))
                logger.warning(
                    "monitoring_job_failed",
                    extra={
                        "job_id": str(id),
                        "exception_type": type(exc).__name__,
                        "attempt": row.attempts,
                        "code": row.error,
                    },
                )
    if result:
        try:
            enrich(engine, claim_data, result, settings, provider)
        except Exception as exc:
            logger.warning(
                "monitoring_summary_interrupted",
                extra={
                    "job_id": str(id),
                    "exception_type": type(exc).__name__,
                },
            )
    return True
