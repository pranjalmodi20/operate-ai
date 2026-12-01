from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from time import perf_counter
from uuid import uuid4

from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from starlette.exceptions import HTTPException

from app.api.auth import router as auth_router
from app.api.auth_security import CSRF_HEADER, BrowserAuth
from app.api.errors import (
    ServiceUnavailable,
    error_response,
    handle_http_error,
    handle_unavailable,
    handle_validation_error,
)
from app.api.health import router
from app.api.organizations import router as organization_router
from app.core.config import Settings
from app.core.logging import configure_logging, logger
from app.domain.identity import IdentityError
from app.persistence.database import create_database_engine


def create_app(settings: Settings | None = None) -> FastAPI:
    config = settings if settings is not None else Settings()
    configure_logging(config.log_level)

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        engine = create_database_engine(config.database_url.get_secret_value())
        application.state.database_engine = engine
        try:
            yield
        finally:
            engine.dispose()

    application = FastAPI(title="Operate AI", version="0.1.0", lifespan=lifespan)
    application.state.browser_auth = BrowserAuth(config)
    application.add_exception_handler(HTTPException, handle_http_error)
    application.add_exception_handler(RequestValidationError, handle_validation_error)
    application.add_exception_handler(ServiceUnavailable, handle_unavailable)
    application.include_router(router)
    application.include_router(auth_router)
    application.include_router(organization_router)

    @application.exception_handler(IdentityError)
    async def handle_identity_error(request: Request, exc: IdentityError) -> Response:
        headers = {"Retry-After": str(exc.retry_after)} if exc.retry_after else None
        return error_response(request, exc.status, exc.code, exc.message, headers)

    @application.middleware("http")
    async def handle_request(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        request_id = uuid4().hex
        request.state.request_id = request_id
        started_at = perf_counter()
        try:
            response = await call_next(request)
        except Exception as exc:
            logger.error(
                "request_failed",
                extra={"request_id": request_id, "exception_type": type(exc).__name__},
            )
            response = error_response(
                request, 500, "internal_error", "The request could not be completed."
            )

        response.headers["X-Request-ID"] = request_id
        response.headers["Cache-Control"] = "no-store"
        logger.info(
            "request_completed",
            extra={
                "request_id": request_id,
                "method": request.method,
                "route": getattr(request.scope.get("route"), "path", None),
                "status": response.status_code,
                "duration_ms": round((perf_counter() - started_at) * 1000, 2),
            },
        )
        return response

    if config.app_env == "development":
        application.add_middleware(
            CORSMiddleware,
            allow_origins=config.cors_origins,
            allow_credentials=True,
            allow_methods=["GET", "POST", "PATCH", "DELETE"],
            allow_headers=[CSRF_HEADER, "Content-Type"],
            expose_headers=["X-Request-ID", "Retry-After"],
        )

    return application
