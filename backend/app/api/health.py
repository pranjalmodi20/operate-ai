from typing import Literal

from fastapi import APIRouter, Request
from pydantic import BaseModel
from sqlalchemy.exc import SQLAlchemyError

from app.api.errors import ErrorEnvelope, ServiceUnavailable
from app.core.logging import logger
from app.persistence.database import check_connection

router = APIRouter(prefix="/api/v1/health", tags=["Health"])


class HealthStatus(BaseModel):
    service: Literal["api", "database"]
    status: Literal["ok"] = "ok"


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
