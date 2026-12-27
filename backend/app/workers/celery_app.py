from functools import lru_cache
from time import monotonic

from celery import Celery
from sqlalchemy.exc import OperationalError

from app.core.background_health import (
    HEARTBEAT_INTERVAL,
    HEARTBEAT_KEY,
    HEARTBEAT_TTL,
    heartbeat_store,
)
from app.core.config import Settings
from app.persistence.database import create_database_engine
from app.persistence.document_storage import get_store
from app.persistence.identity import utcnow
from app.workers import agents, documents, integrations, meetings, monitoring, predictions, rag
from app.workers.outbox import drain
from app.workers.telemetry import configure_worker_telemetry

settings = Settings()
app = Celery("operate_ai", broker=settings.redis_url.get_secret_value())
if settings.app_env == "production":
    configure_worker_telemetry(settings.log_level)
app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    task_ignore_result=True,
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    broker_connection_retry_on_startup=True,
    broker_transport_options={"visibility_timeout": 900, "socket_connect_timeout": 3},
    worker_prefetch_multiplier=1,
    beat_schedule={
        "check-scheduled-worker": {
            "task": "operate_ai.heartbeat",
            "schedule": HEARTBEAT_INTERVAL,
            "options": {"expires": HEARTBEAT_INTERVAL * 2},
        },
        "drain-document-processing-jobs": {
            "task": "operate_ai.drain_documents",
            "schedule": 5.0,
            "options": {"expires": 30},
        },
        "drain-meeting-processing-jobs": {
            "task": "operate_ai.process_meeting",
            "schedule": 5.0,
            "options": {"expires": 30},
        },
        "advance-agent-workflows": {
            "task": "operate_ai.advance_agent",
            "schedule": 3.0,
            "options": {"expires": 30},
        },
        "index-workspace-sources": {
            "task": "operate_ai.index_workspace_source",
            "schedule": 3.0,
            "options": {"expires": 30},
        },
        "synchronize-workspace-integrations": {
            "task": "operate_ai.sync_integrations",
            "schedule": 15.0,
            "options": {"expires": 30},
        },
        "capture-task-prediction-history": {
            "task": "operate_ai.capture_prediction_history",
            "schedule": 60.0,
            "options": {"expires": 55},
        },
        "run-project-monitoring": {
            "task": "operate_ai.monitor_projects",
            "schedule": 10.0,
            "options": {"expires": 30},
        },
        "drain-project-intelligence-outbox": {
            "task": "operate_ai.drain_intelligence",
            "schedule": 5.0,
            "options": {"expires": 30},
        },
    },
)


def runtime_engine(url: str):
    production = settings.app_env == "production"
    return create_database_engine(url, require_rls=production, forbid_approval_decisions=production)


@app.task(name="operate_ai.heartbeat", ignore_result=True)
def heartbeat():
    with heartbeat_store(settings.redis_url.get_secret_value()) as redis:
        redis.set(HEARTBEAT_KEY, "ok", ex=HEARTBEAT_TTL)


@lru_cache
def engine():
    url = settings.intelligence_database_url
    if url is None:
        if settings.app_env == "production":
            raise RuntimeError("Set INTELLIGENCE_DATABASE_URL for the scoped worker role.")
        url = settings.database_url
    return runtime_engine(url.get_secret_value())


@app.task(
    name="operate_ai.drain_intelligence",
    autoretry_for=(OperationalError,),
    retry_backoff=True,
    max_retries=4,
)
def drain_intelligence():
    return drain(engine())


@lru_cache
def document_engine():
    url = settings.document_database_url
    if url is None:
        if settings.app_env == "production":
            raise RuntimeError("Set DOCUMENT_DATABASE_URL for the scoped document worker role.")
        url = settings.database_url
    return runtime_engine(url.get_secret_value())


@app.task(name="operate_ai.drain_documents", soft_time_limit=75, time_limit=90)
def drain_documents():
    return documents.drain(document_engine(), get_store(settings), limit=4)


@lru_cache
def meeting_engine():
    url = settings.meeting_database_url
    if url is None:
        if settings.app_env == "production":
            raise RuntimeError("Set MEETING_DATABASE_URL for the scoped meeting worker role.")
        url = settings.database_url
    return runtime_engine(url.get_secret_value())


@app.task(name="operate_ai.process_meeting", soft_time_limit=65, time_limit=75)
def process_meeting():
    if settings.meeting_ai_enabled:
        return meetings.process_one(meeting_engine(), settings)
    return False


@lru_cache
def rag_engine():
    url = settings.rag_database_url
    if url is None:
        if settings.app_env == "production":
            raise RuntimeError("Set RAG_DATABASE_URL for the scoped indexing worker.")
        url = settings.database_url
    return runtime_engine(url.get_secret_value())


@app.task(name="operate_ai.index_workspace_source", soft_time_limit=360, time_limit=400)
def index_workspace_source():
    if settings.rag_enabled:
        return rag.process_one(rag_engine(), settings)
    return False


@lru_cache
def agent_control_engine():
    url = settings.agent_control_database_url
    if url is None:
        if settings.app_env == "production":
            raise RuntimeError(
                "Set AGENT_CONTROL_DATABASE_URL for the agent queue and checkpoints."
            )
        url = settings.database_url
    return runtime_engine(url.get_secret_value())


@lru_cache
def agent_business_engine():
    return runtime_engine(settings.database_url.get_secret_value())


@app.task(name="operate_ai.advance_agent", soft_time_limit=70, time_limit=85)
def advance_agent():
    if settings.app_env == "production" and settings.agent_control_database_url is None:
        return False
    return agents.process_one(agent_business_engine(), agent_control_engine(), settings)


@app.task(
    name="operate_ai.monitor_projects",
    soft_time_limit=65,
    time_limit=80,
    autoretry_for=(OperationalError,),
    retry_backoff=True,
    max_retries=3,
)
def monitor_projects():
    worker = engine()
    deadline = monotonic() + 45
    scheduled = monitoring.schedule(worker, utcnow())
    for _ in range(10):
        if monotonic() >= deadline or not monitoring.process_one(
            worker, agent_business_engine(), settings
        ):
            break
    return scheduled


@app.task(
    name="operate_ai.capture_prediction_history",
    soft_time_limit=45,
    time_limit=55,
    autoretry_for=(OperationalError,),
    retry_backoff=True,
    max_retries=3,
)
def capture_prediction_history():
    worker = engine()
    deadline = monotonic() + 35
    captured = 0
    while captured < 100 and monotonic() < deadline and predictions.collect_one(worker):
        captured += 1
    return captured


@lru_cache
def integration_engine():
    url = settings.integration_database_url or settings.database_url
    return runtime_engine(url.get_secret_value())


@app.task(
    name="operate_ai.sync_integrations",
    soft_time_limit=55,
    time_limit=65,
    autoretry_for=(OperationalError,),
    retry_backoff=True,
    max_retries=3,
)
def sync_integrations():
    if not settings.github_client_id or (
        settings.app_env == "production" and settings.integration_database_url is None
    ):
        return 0
    return integrations.drain(integration_engine(), agent_business_engine(), settings)
