from functools import lru_cache

from celery import Celery
from sqlalchemy.exc import OperationalError

from app.core.config import Settings
from app.persistence.database import create_database_engine
from app.persistence.document_storage import get_store
from app.workers import documents, meetings
from app.workers.outbox import drain

settings = Settings()
app = Celery("operate_ai", broker=settings.redis_url.get_secret_value())
app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    task_ignore_result=True,
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    broker_connection_retry_on_startup=True,
    worker_prefetch_multiplier=1,
    beat_schedule={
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
        "drain-project-intelligence-outbox": {
            "task": "operate_ai.drain_intelligence",
            "schedule": 5.0,
            "options": {"expires": 30},
        },
    },
)


@lru_cache
def engine():
    url = settings.intelligence_database_url
    if url is None:
        if settings.app_env == "production":
            raise RuntimeError("Set INTELLIGENCE_DATABASE_URL for the scoped worker role.")
        url = settings.database_url
    return create_database_engine(url.get_secret_value())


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
    return create_database_engine(url.get_secret_value())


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
    return create_database_engine(url.get_secret_value())


@app.task(name="operate_ai.process_meeting", soft_time_limit=65, time_limit=75)
def process_meeting():
    if settings.meeting_ai_enabled:
        return meetings.process_one(meeting_engine(), settings)
    return False
