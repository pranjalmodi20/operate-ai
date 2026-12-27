from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from time import perf_counter
from uuid import uuid4

from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from starlette.exceptions import HTTPException

from app.ai.providers import Provider
from app.ai.rag import Embedder
from app.api.agents import router as agent_router
from app.api.approvals import router as approval_router
from app.api.auth import router as auth_router
from app.api.auth_security import CSRF_HEADER, BrowserAuth
from app.api.chat import router as chat_router
from app.api.chat_socket import ChatHub
from app.api.chat_socket import router as socket_router
from app.api.documents import router as document_router
from app.api.errors import (
    ServiceUnavailable,
    error_response,
    handle_http_error,
    handle_unavailable,
    handle_validation_error,
)
from app.api.health import router
from app.api.integrations import router as integrations_router
from app.api.intelligence import router as intelligence_router
from app.api.meetings import router as meeting_router
from app.api.monitoring import router as monitoring_router
from app.api.organizations import router as organization_router
from app.api.planning import router as planning_router
from app.api.projects import router as project_router
from app.api.rag import router as rag_router
from app.api.request_limits import RequestBodyLimit
from app.api.search import router as search_router
from app.api.tasks import router as task_router
from app.core.config import Settings
from app.core.logging import configure_logging, logger
from app.domain.identity import IdentityError
from app.persistence.database import create_database_engine


def create_app(
    settings: Settings | None = None,
    *,
    planning_provider: Provider | None = None,
    meeting_provider: Provider | None = None,
    rag_provider: Provider | None = None,
    rag_embedder: Embedder | None = None,
) -> FastAPI:
    config = settings if settings is not None else Settings()
    configure_logging(config.log_level)

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        engine = create_database_engine(
            config.database_url.get_secret_value(), require_rls=config.app_env == "production"
        )
        application.state.database_engine = engine
        application.state.chat_hub = ChatHub(config.redis_url.get_secret_value())
        try:
            yield
        finally:
            await application.state.chat_hub.close()
            engine.dispose()

    production = config.app_env == "production"
    application = FastAPI(
        title="Operate AI",
        version="0.1.0",
        lifespan=lifespan,
        openapi_url=None if production else "/openapi.json",
    )
    application.state.browser_auth = BrowserAuth(config)
    application.state.settings = config
    application.state.planning_provider = planning_provider
    application.state.meeting_provider = meeting_provider
    application.state.rag_provider = rag_provider
    application.state.rag_embedder = rag_embedder
    application.add_exception_handler(HTTPException, handle_http_error)
    application.add_exception_handler(RequestValidationError, handle_validation_error)
    application.add_exception_handler(ServiceUnavailable, handle_unavailable)
    application.include_router(router)
    application.include_router(auth_router)
    application.include_router(organization_router)
    application.include_router(project_router)
    application.include_router(task_router)
    application.include_router(approval_router)
    application.include_router(planning_router)
    application.include_router(intelligence_router)
    application.include_router(integrations_router)
    application.include_router(monitoring_router)

    application.include_router(chat_router)
    application.include_router(document_router)
    application.include_router(meeting_router)
    application.include_router(rag_router)
    application.include_router(search_router)
    application.include_router(agent_router)
    application.include_router(socket_router)

    @application.exception_handler(IdentityError)
    async def handle_identity_error(request: Request, exc: IdentityError) -> Response:
        headers = {"Retry-After": str(exc.retry_after)} if exc.retry_after else None
        return error_response(request, exc.status, exc.code, exc.message, headers)

    application.add_middleware(RequestBodyLimit)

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
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Frame-Options"] = "DENY"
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
