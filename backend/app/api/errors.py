from http import HTTPStatus

from fastapi import Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from starlette.exceptions import HTTPException


class ErrorDetail(BaseModel):
    code: str
    message: str
    request_id: str
    details: list[str]


class ErrorEnvelope(BaseModel):
    error: ErrorDetail


class ServiceUnavailable(Exception):
    """A required service could not complete its health check."""


def error_response(
    request: Request,
    status: int,
    code: str,
    message: str,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    error = ErrorDetail(code=code, message=message, request_id=request.state.request_id, details=[])
    return JSONResponse(
        status_code=status,
        content=ErrorEnvelope(error=error).model_dump(),
        headers=headers,
    )


async def handle_http_error(request: Request, exc: HTTPException) -> JSONResponse:
    status = HTTPStatus(exc.status_code) if exc.status_code in HTTPStatus else None
    code = status.name.lower() if status else "http_error"
    message = f"{status.phrase}." if status else "The request could not be completed."
    return error_response(request, exc.status_code, code, message, exc.headers)


async def handle_validation_error(request: Request, _exc: RequestValidationError) -> JSONResponse:
    return error_response(request, 422, "invalid_input", "The request contains invalid input.")


async def handle_unavailable(request: Request, _exc: ServiceUnavailable) -> JSONResponse:
    return error_response(
        request, 503, "database_unavailable", "The database check could not be completed."
    )
