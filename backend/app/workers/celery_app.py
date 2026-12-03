from functools import lru_cache

from celery import Celery
from sqlalchemy.exc import OperationalError

from app.core.config import Settings
from app.persistence.database import create_database_engine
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
        "drain-project-intelligence-outbox": {
            "task": "operate_ai.drain_intelligence",
            "schedule": 5.0,
            "options": {"expires": 30},
        }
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
