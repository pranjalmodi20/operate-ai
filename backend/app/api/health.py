import asyncio
from functools import lru_cache
from pathlib import Path
from typing import Literal

from alembic.script import ScriptDirectory
from fastapi import APIRouter, Request, Response
from pydantic import BaseModel
from redis.exceptions import RedisError
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from starlette import status
from starlette.concurrency import run_in_threadpool

from app.api.errors import ErrorEnvelope, ServiceUnavailable, error_response
from app.core.background_health import HEARTBEAT_KEY, heartbeat_store
from app.core.logging import logger
from app.persistence.database import check_connection

router = APIRouter(prefix="/api/v1/health", tags=["Health"])


class HealthStatus(BaseModel):
    service: Literal["api", "database", "readiness"]
    status: Literal["ok"] = "ok"


class BackgroundHealth(BaseModel):
    redis: Literal["ok", "unavailable"]
    scheduled_worker: Literal["ok", "stale", "unknown"]


@router.get(
    "/background", response_model=BackgroundHealth, responses={503: {"model": BackgroundHealth}}
)
def background_health(request: Request, response: Response) -> BackgroundHealth:
    try:
        with heartbeat_store(request.app.state.settings.redis_url.get_secret_value()) as redis:
            current = redis.exists(HEARTBEAT_KEY)
    except (RedisError, ValueError):
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        return BackgroundHealth(redis="unavailable", scheduled_worker="unknown")
    if not current:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        return BackgroundHealth(redis="ok", scheduled_worker="stale")
    return BackgroundHealth(redis="ok", scheduled_worker="ok")


@router.get("", response_model=HealthStatus)
def application_health() -> HealthStatus:
    return HealthStatus(service="api")


@router.get("/db", response_model=HealthStatus, responses={503: {"model": ErrorEnvelope}})
def database_health(request: Request) -> HealthStatus:
    try:
        check_connection(request.app.state.database_engine)
    except SQLAlchemyError as exc:
        logger.warning(
            "database_check_failed",
            extra={"request_id": request.state.request_id, "exception_type": type(exc).__name__},
        )
        raise ServiceUnavailable from None
    return HealthStatus(service="database")


@lru_cache(maxsize=1)
def expected_revisions() -> frozenset[str]:
    scripts = ScriptDirectory(str(Path(__file__).resolve().parents[2] / "alembic"))
    return frozenset(scripts.get_heads())


def schema_ready(engine) -> bool:
    with engine.connect() as conn:
        revisions = frozenset(conn.scalars(text("SELECT version_num FROM public.alembic_version")))
        has_vector = conn.scalar(
            text("SELECT EXISTS (SELECT FROM pg_extension WHERE extname = 'vector')")
        )
        return revisions == expected_revisions() and has_vector is True


@router.get("/ready", response_model=HealthStatus, responses={503: {"model": ErrorEnvelope}})
async def readiness(request: Request):
    try:
        if not await run_in_threadpool(schema_ready, request.app.state.database_engine):
            component = "schema"
        elif await asyncio.wait_for(request.app.state.chat_hub.redis.ping(), timeout=1.5):
            return HealthStatus(service="readiness")
        else:
            component = "redis"
    except SQLAlchemyError:
        component = "database"
    except (RedisError, OSError, TimeoutError):
        component = "redis"
    logger.warning(
        "readiness_check_failed",
        extra={"request_id": request.state.request_id, "component": component},
    )
    return error_response(request, 503, "not_ready", "The application is not ready.")
