from contextlib import contextmanager
from dataclasses import dataclass
from datetime import timedelta
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.ai import agents as graph
from app.ai import providers
from app.domain import (
    approvals,
    integrations,
    intelligence,
    meetings,
    organizations,
    planning,
    projects,
    rag,
    tasks,
)
from app.domain.action_policy import EvidenceInput
from app.domain.identity import IdentityError
from app.integrations.github import Unavailable
from app.persistence.agents import AgentJob, AgentRun
from app.persistence.approvals import ApprovalDecision
from app.persistence.identity import User, utcnow
from app.persistence.meetings import MeetingAction, MeetingDecision, MeetingJob, MeetingSummary

TERMINAL = frozenset({"completed", "failed", "rejected", "expired", "cancelled"})


def visible(scope):
    organization = scope.organization.id
    actor = scope.membership.user_id
    return (
        AgentRun.organization_id == organization,
        AgentRun.user_id == actor,
        func.public.rag_can_read(organization, AgentRun.project_id, "thread", AgentRun.id, actor),
        AgentRun.meeting_id.is_(None)
        | func.public.rag_can_read(
            organization, AgentRun.project_id, "meeting", AgentRun.meeting_id, actor
        ),
    )


def get(db, scope, id, *, lock=False):
    query = select(AgentRun).where(AgentRun.id == id, *visible(scope))
    row = db.scalar(query.with_for_update() if lock else query)
    if row is None:
        raise organizations.missing()
    return row


def authorize(db, workspace, actor_id, *, write=False):
    actor = db.get(User, actor_id)
    if actor is None or actor.status != "active":
        raise organizations.denied()
    organizations.identify(db, actor)
    return organizations.authorize(db, actor, workspace, write=write), actor


def create(db, scope, actor, request: graph.Request):
    if request.meeting_id:
        meeting, project = meetings.resolve(db, scope, request.meeting_id)
        if request.project_id is not None and request.project_id != meeting.project_id:
            raise organizations.missing()
        request.project_id = meeting.project_id
        if request.meeting_action:
            if project is None or meeting.creator_id != actor.id:
                raise organizations.denied()
            project.require("owner", "editor")
    if request.project_id:
        project = projects.authorize(db, scope, request.project_id)
        if request.request_approval and graph.route(request) == "risk":
            project.require("owner", "editor")
    if request.github_source:
        integrations.source(db, scope, request.project_id, request.github_source)
    if request.revision:
        planning.get(db, scope, request.revision.run_id, own=True)
    row = AgentRun(
        user_id=actor.id,
        organization_id=scope.organization.id,
        project_id=request.project_id,
        meeting_id=request.meeting_id,
        workflow=graph.route(request),
        request=request.model_dump(mode="json"),
    )
    db.add(row)
    db.flush()
    db.add(
        AgentJob(
            id=row.id,
            organization_id=row.organization_id,
            user_id=row.user_id,
            done=False,
            attempts=0,
            available_at=utcnow(),
        )
    )
    return row


def result(summary, tool, *, evidence=None, data=None, proposal=None):
    state = {
        "status": "completed",
        "tools": [{"tool": tool, "summary": summary}],
        "evidence": evidence or [],
        "result": {"summary": summary, **(data or {})},
    }
    if proposal is not None:
        state["proposal"] = proposal
    return state


def ref(kind, id):
    return {"kind": kind, "id": str(id)}


def target(id):
    if id is None:
        raise organizations.missing()
    return UUID(str(id))


def execution_summary(request, receipt):
    return {
        "status": "completed" if receipt.status == "executed" else "failed",
        "approval_status": request.status,
        "execution": {
            "status": receipt.status,
            "revision": receipt.revision,
            "result": receipt.result,
            "error_code": receipt.error_code,
        },
    }


def normalized_state(state, *, status=None):
    return {
        "status": status or state["status"],
        "tools": state.get("tools", []),
        "evidence": state.get("evidence", []),
        "result": state.get("result", {}),
        "proposal": state.get("proposal"),
        "approval_status": state.get("approval_status"),
        "execution": state.get("execution"),
    }


def meeting_output(db, scope, id):
    meeting, _ = meetings.resolve(db, scope, id)
    summary = db.get(MeetingSummary, (meeting.organization_id, meeting.id))
    if summary is None:
        return None
    decisions = db.scalars(
        select(MeetingDecision)
        .where(
            *meetings.scoped(MeetingDecision, meeting),
        )
        .order_by(MeetingDecision.id)
    ).all()
    actions = db.scalars(
        select(MeetingAction)
        .where(
            *meetings.scoped(MeetingAction, meeting),
        )
        .order_by(MeetingAction.id)
    ).all()
    return {
        "title": meeting.title,
        "summary": summary.report["summary"],
        "decisions": [
            {"text": row.content["text"], "classification": row.content["classification"]}
            for row in decisions
        ],
        "actions": [
            {"title": row.content["title"], "description": row.content["description"]}
            for row in actions
        ],
    }


@dataclass(frozen=True)
class BudgetProvider:
    services: "Services"
    provider: providers.Provider

    def generate(self, context, *, timeout, max_tokens):
        # Bytes produce a conservative input bound for the configured tokenizer. Reserve
        # an allowance for the system prompt, JSON schema, and response envelope.
        self.services.charge(len(context.encode("utf-8")) + max_tokens + 4096)
        return self.provider.generate(context, timeout=min(timeout, 15), max_tokens=max_tokens)


class Services:
    def __init__(self, engine, settings, workspace, actor, id, providers_override=None):
        self.engine = engine
        self.settings = settings
        self.workspace, self.actor, self.id = workspace, actor, id
        self.providers = providers_override or {}

    @contextmanager
    def scope(self, *, write=False):
        with Session(self.engine, expire_on_commit=False) as db, db.begin():
            workspace, actor = authorize(db, self.workspace, self.actor, write=write)
            run = get(db, workspace, self.id, lock=write)
            yield db, workspace, actor, run

    def supervisor(self):
        with self.scope() as (_, _, _, run):
            return graph.route(graph.Request.model_validate(run.request))

    def charge(self, amount):
        with self.scope(write=True) as (_, _, _, run):
            if run.usage_bound + amount > self.settings.agent_token_budget:
                raise IdentityError(
                    409, "agent_token_budget", "The workflow reached its model budget."
                )
            run.usage_bound += amount

    def specialize(self, agent):
        if agent == "planning":
            return self.plan()
        if agent == "knowledge":
            return self.knowledge()
        if agent == "meeting":
            return self.meeting()
        return self.project_report(agent)

    def project_report(self, mode):
        with self.scope() as (db, workspace, _, run):
            scope = projects.authorize(db, workspace, target(run.project_id))
            project = scope.project
            total, done, progress = tasks.progress(db, project)
            if total > 1500:
                raise IdentityError(
                    409, "agent_project_limit", "This project exceeds the agent task limit."
                )
            report = intelligence.cached(db, project)
            risks = report["risks"][:8]
            evidence = [ref("project", project.id)]
            for item in risks:
                evidence.extend(ref("task", id) for id in item["task_ids"][:3])
                evidence.extend(ref("milestone", id) for id in item["milestone_ids"][:2])
            evidence = list({(item["kind"], item["id"]): item for item in evidence}.values())[:20]
            proposal = None
            if mode == "risk" and risks and run.request["request_approval"]:
                proposal = {"kind": "mitigate_risk", "target": str(project.id)}
            data = {
                "project_name": project.name,
                "health": report["health"],
                "as_of": report["as_of"],
                "task_count": total,
                "completed_tasks": done,
                "completion_percentage": progress,
                "deadline": project.deadline.isoformat(),
                "forecast": report["estimated_completion_date"],
                "blocked_task_count": len(report["blocked_tasks"]),
                "critical_path": report["critical_path"][:10],
                "risks": risks,
                "milestones_complete": report["milestones_completed"],
                "milestones_total": report["milestones_total"],
                "workload_alerts": sum(
                    item["code"] == "workload_exceeds_availability" for item in report["risks"]
                ),
            }
            return result(
                f"{done} of {total} tasks complete. {len(report['blocked_tasks'])} blocked.",
                {
                    "monitoring": "project_progress",
                    "risk": "dependency_and_workload_risks",
                    "reporting": "project_report",
                }[mode],
                evidence=evidence,
                data=data,
                proposal=proposal,
            )

    def plan(self):
        with self.scope(write=True) as (db, workspace, actor, run):
            request = graph.Request.model_validate(run.request)
            if run.artifact_id:
                artifact = planning.get(db, workspace, run.artifact_id, own=True)
            elif request.revision:
                revision = request.revision
                artifact = planning.get(db, workspace, revision.run_id, own=True)
                planning.save(db, workspace, artifact, revision.plan, revision.version)
            else:
                artifact = planning.reserve(db, workspace, actor, request.plan_brief, self.settings)
            run.artifact_id = artifact.id
        if artifact.status == "running":
            options = self.settings.model_copy(
                update={
                    "ai_max_attempts": 2,
                    "ai_max_output_tokens": min(5000, self.settings.ai_max_output_tokens),
                }
            )
            try:
                provider = self.providers.get("planning") or providers.configured_provider(options)
                changes = planning.generate(artifact, options, BudgetProvider(self, provider))
            except (providers.ProviderError, IdentityError) as error:
                changes = {"status": "failed", "error_code": error.code, "updated_at": utcnow()}
            with self.scope(write=True) as (db, workspace, _, _):
                artifact = planning.get(db, workspace, artifact.id, own=True)
                if artifact.status == "running":
                    for field, value in changes.items():
                        setattr(artifact, field, value)
        if artifact.status == "failed":
            raise IdentityError(
                409, artifact.error_code or "planner_failed", "Planning could not finish."
            )
        proposal = None
        if artifact.status == "draft" and request.request_approval:
            proposal = {"kind": "publish_plan", "target": str(artifact.id)}
        return result(
            "Planning draft is ready."
            if artifact.status == "draft"
            else "Planning needs clarification.",
            "planning_validation",
            evidence=[ref("planning", artifact.id)],
            data={"planning_id": str(artifact.id), "questions": artifact.questions},
            proposal=proposal,
        )

    def knowledge(self):
        with self.scope() as (db, workspace, _, run):
            question, project = run.request["question"], run.project_id
            github_source = run.request.get("github_source")
            if github_source:
                try:
                    provider = integrations.client(self.settings)
                    integrations.authorized_items(
                        db,
                        workspace,
                        project,
                        UUID(github_source),
                        self.settings,
                        provider,
                    )
                except Unavailable as exc:
                    raise integrations.error(exc) from None
                return result(
                    "Authorized pull request metadata checked.",
                    "github_pull_requests",
                    data={"github_source": github_source},
                )
        mode = rag.intent(question)
        if mode:
            answer = {"kind": "facts", "mode": mode}
        elif not self.settings.rag_enabled:
            answer = {"kind": "disabled"}
        else:
            if self.settings.rag_embedding_provider:
                self.charge(len(question.encode("utf-8")) + 512)
            embedding = rag.query_embedding(self.settings, question, self.providers.get("embedder"))
            with self.scope() as (db, workspace, _, _):
                evidence = rag.search(db, workspace, project, self.settings, question, embedding)
            provider = self.providers.get("knowledge")
            if evidence and (provider or self.settings.ai_provider):
                from app.ai.rag import PROMPT, Answer

                provider = provider or providers.configured_provider(
                    self.settings,
                    instructions=PROMPT,
                    schema_model=Answer,
                    schema_name="workspace_evidence",
                )
                provider = BudgetProvider(self, provider)
            try:
                answer = rag.select_result(self.settings, question, evidence, provider)
            except ValueError:
                answer = {"kind": "insufficient"}
        citations = [ref("source", item["id"]) for item in answer.get("spans", [])]
        return result(
            "Workspace data checked." if mode else "Authorized workspace evidence checked.",
            "structured_project_data" if mode else "workspace_retrieval",
            evidence=citations,
            data={"knowledge": answer},
        )

    def meeting(self):
        with self.scope() as (db, workspace, _, run):
            meeting, _ = meetings.resolve(db, workspace, target(run.meeting_id))
            key = (meeting.organization_id, meeting.id)
            summary = db.get(MeetingSummary, key)
            if summary is None:
                raise IdentityError(
                    409, "agent_meeting_unavailable", "The meeting analysis is unavailable."
                )
            decision_count = db.scalar(
                select(func.count())
                .select_from(MeetingDecision)
                .where(
                    *meetings.scoped(MeetingDecision, meeting),
                )
            )
            action_count = db.scalar(
                select(func.count())
                .select_from(MeetingAction)
                .where(
                    *meetings.scoped(MeetingAction, meeting),
                )
            )
            request = graph.Request.model_validate(run.request)
            proposal = None
            if request.meeting_action:
                proposal = {"kind": "meeting_task", "target": str(request.meeting_action.action_id)}
            return result(
                f"Meeting analysis contains {decision_count} decisions "
                f"and {action_count} action items.",
                "meeting_intelligence",
                evidence=[ref("meeting", meeting.id)],
                data={"meeting_id": str(meeting.id)},
                proposal=proposal,
            )

    def propose(self, proposal):
        with self.scope(write=True) as (db, workspace, actor, run):
            if run.approval_id is not None:
                return str(run.approval_id)
            kind = proposal["kind"]
            id = target(proposal["target"])
            if kind == "publish_plan":
                if id != run.artifact_id:
                    raise organizations.missing()
                artifact = planning.get(db, workspace, id, own=True)
                approval_id = approvals.submit_plan(
                    db,
                    workspace,
                    actor,
                    artifact,
                    artifact.version,
                    defer_execution=True,
                )
            elif kind == "meeting_task":
                meeting, scope = meetings.resolve(db, workspace, target(run.meeting_id), write=True)
                data = graph.Request.model_validate(run.request).meeting_action
                if not data or data.action_id != id or not data.share_with_project_reviewers:
                    raise organizations.denied()
                approval_id = meetings.submit_action(
                    db,
                    meeting,
                    scope,
                    actor,
                    id,
                    data,
                    defer_execution=True,
                )
            elif kind == "mitigate_risk":
                scope = projects.authorize(db, workspace, id)
                if scope.project.id != run.project_id:
                    raise organizations.missing()
                risks = intelligence.cached(db, scope.project)["risks"]
                if not risks:
                    raise IdentityError(
                        409, "agent_risk_changed", "The identified risk is no longer present."
                    )
                risk = risks[0]
                evidence = [
                    EvidenceInput(kind="project", id=id),
                    *(EvidenceInput(kind="task", id=target(task)) for task in risk["task_ids"][:4]),
                ]
                approval_id = approvals.submit(
                    db,
                    scope,
                    actor,
                    agent_name="Risk Agent",
                    action_type="task_create",
                    target_id=id,
                    expires_in_minutes=1440,
                    evidence=evidence,
                    payload={
                        "title": f"Mitigate: {risk['summary']}"[:120],
                        "description": risk["explanation"]
                        + " Review the evidence and agree on a mitigation.",
                    },
                    reasoning=(
                        "The dependency and workload assessment found a risk that needs review."
                    ),
                    defer_execution=True,
                ).id
            else:
                raise organizations.denied()
            run.approval_id = approval_id
            return str(approval_id)

    def approval_state(self, id):
        with self.scope() as (db, scope, actor, run):
            if run.approval_id != id:
                raise organizations.missing()
            review = approvals.get(db, scope, id)
            if review.request.initiator_id != actor.id:
                raise organizations.denied()
            return approvals.effective_status(review.request)

    def finalize(self, approval_id):
        id = target(approval_id)
        with self.scope(write=True) as (db, scope, actor, run):
            if run.approval_id != id:
                raise organizations.missing()
            review = approvals.get(db, scope, id)
            request = review.request
            if request.initiator_id != actor.id:
                raise organizations.denied()
            approvals.expire_open(db, request, actor)
            status = approvals.effective_status(request)
            if status in ("rejected", "cancelled", "expired"):
                return {"status": status, "approval_status": status}
            if status != "approved":
                raise organizations.denied()
            decision = db.get(
                ApprovalDecision, (request.organization_id, id, request.current_revision)
            )
            if decision is None or decision.kind != "approved":
                raise organizations.denied()
            receipt = approvals.receipt(db, request)
            if receipt.status in ("executed", "failed"):
                return execution_summary(request, receipt)
            reviewer_id = decision.reviewer_id
        with Session(self.engine) as db, db.begin():
            scope, reviewer = authorize(db, self.workspace, reviewer_id, write=True)
            review = approvals.get(db, scope, id)
            receipt = approvals.execute(db, review, reviewer)
            return execution_summary(review.request, receipt)

    def meeting_pending(self):
        with self.scope() as (db, _, _, run):
            if not run.meeting_id:
                return False
            job = db.get(MeetingJob, (run.organization_id, run.meeting_id))
            pending = job is None or job.state in ("queued", "transcribing", "analyzing")
            if pending and run.created_at < utcnow() - timedelta(minutes=15):
                raise IdentityError(
                    409, "agent_source_timeout", "The meeting source did not finish in time."
                )
            return pending
