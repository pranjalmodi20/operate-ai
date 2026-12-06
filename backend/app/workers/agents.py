from dataclasses import dataclass
from datetime import timedelta
from uuid import UUID, uuid4

import psycopg
from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.types import Command
from langsmith import tracing_context
from psycopg.rows import dict_row
from sqlalchemy import select
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from app.ai import agents as graph
from app.ai.providers import ProviderError
from app.core.logging import logger
from app.domain import agents, approvals
from app.domain.identity import IdentityError
from app.persistence.agents import AgentJob
from app.persistence.identity import utcnow

MAX_ATTEMPTS = 3


@dataclass(frozen=True)
class Claim:
    id: UUID
    workspace: UUID
    actor: UUID
    lease: UUID
    attempt: int


def claim_next(control):
    with Session(control) as db, db.begin():
        now = utcnow()
        job = db.scalar(
            select(AgentJob)
            .where(~AgentJob.done, AgentJob.available_at <= now)
            .order_by(AgentJob.available_at, AgentJob.id)
            .limit(1)
            .with_for_update(skip_locked=True)
        )
        if job is None:
            return None
        job.attempts += 1
        job.lease = uuid4()
        job.available_at = now + timedelta(seconds=110)
        return Claim(job.id, job.organization_id, job.user_id, job.lease, job.attempts)


def settle(control, claim, *, done, retry=False, delay=3):
    with Session(control) as db, db.begin():
        job = db.get(AgentJob, claim.id, with_for_update=True)
        if job is None or job.lease != claim.lease:
            return
        job.done = done
        job.lease = None
        job.available_at = utcnow() + timedelta(seconds=delay)
        if not retry:
            job.attempts = 0


def save(services, status, *, state=None, error=None):
    with services.scope(write=True) as (_, _, _, row):
        row.status = status
        row.error_code = error
        row.updated_at = utcnow()
        if state is not None:
            row.result = agents.normalized_state(state, status=status)


def postgres(control):
    dsn = make_url(control.url).set(drivername="postgresql").render_as_string(hide_password=False)
    return psycopg.connect(
        dsn,
        autocommit=True,
        prepare_threshold=0,
        row_factory=dict_row,
        connect_timeout=4,
        options="-csearch_path=agent_checkpoints,pg_catalog -cstatement_timeout=5000",
    )


def tick(services, control):
    with services.scope() as (_, _, _, run):
        if run.status in agents.TERMINAL:
            return True
        initial = {
            "graph_version": graph.GRAPH_VERSION,
            "workflow_id": str(run.id),
            "organization_id": str(run.organization_id),
            "user_id": str(run.user_id),
            "project_id": str(run.project_id) if run.project_id else None,
        }
        already_waited = run.status == "waiting_approval"
    with postgres(control) as connection, tracing_context(enabled=False):
        workflow = graph.compile_graph(PostgresSaver(connection))
        config = {
            "configurable": {"thread_id": initial["workflow_id"]},
            "recursion_limit": graph.MAX_STEPS,
        }
        snapshot = workflow.get_state(config)
        if snapshot.values and any(
            snapshot.values.get(key) != value for key, value in initial.items()
        ):
            raise IdentityError(
                409, "agent_checkpoint_mismatch", "The saved workflow could not be resumed."
            )

        if snapshot.values and not snapshot.next:
            state = snapshot.values
        elif not snapshot.values and services.meeting_pending():
            save(services, "waiting_source")
            return False
        else:
            payload = initial if not snapshot.values else None
            if any(task.interrupts for task in snapshot.tasks):
                approval_id = UUID(snapshot.values["approval_id"])
                status = services.approval_state(approval_id)
                if status in approvals.OPEN:
                    if not already_waited:
                        save(services, "waiting_approval", state=snapshot.values)
                    return False
                # The resumed node rereads the persisted decision.
                payload = Command(resume="authority_checked")
            save(services, "running")
            state = workflow.invoke(payload, config, context=services, durability="sync")
            if state.get("__interrupt__"):
                save(services, "waiting_approval", state=state)
                return False

        failure = (state.get("execution") or {}).get("error_code")
        save(services, state["status"], state=state, error=failure)
        return True


def process_one(business, control, settings, providers=None):
    claim = claim_next(control)
    if claim is None:
        return False
    services = agents.Services(
        business, settings, claim.workspace, claim.actor, claim.id, providers
    )
    try:
        if claim.attempt > MAX_ATTEMPTS:
            save(services, "failed", error="agent_retry_exhausted")
            done = True
        else:
            done = tick(services, control)
        settle(control, claim, done=done)
    except (IdentityError, ProviderError) as error:
        retry = (
            isinstance(error, ProviderError) and error.retryable and claim.attempt < MAX_ATTEMPTS
        )
        if not retry:
            record_failure(services, error.code)
        settle(control, claim, done=not retry, retry=retry, delay=2**claim.attempt)
    except Exception as error:
        logger.warning("agent_worker_failed", extra={"exception_type": type(error).__name__})
        retry = claim.attempt < MAX_ATTEMPTS
        if not retry:
            record_failure(services, "agent_worker_failed")
        settle(control, claim, done=not retry, retry=retry, delay=2**claim.attempt)
    return True


def record_failure(services, code):
    try:
        save(services, "failed", error=code)
    except IdentityError:
        # The initiating user no longer has access to the workspace or source.
        return
