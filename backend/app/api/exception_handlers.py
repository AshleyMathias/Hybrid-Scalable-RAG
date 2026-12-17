"""Client error bodies. Internal exception text stays in logs."""

import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.exceptions import AppError
from app.core.request_context import request_id_var

logger = logging.getLogger(__name__)

_HTTP_ERRORS: dict[int, tuple[str, str]] = {
    400: ("validation_error", "The request is invalid."),
    401: ("unauthenticated", "Authentication is required."),
    403: ("forbidden", "You do not have access to this resource."),
    404: ("not_found", "The requested resource was not found."),
    405: ("method_not_allowed", "The method is not allowed."),
    409: ("conflict", "The request conflicts with the current state."),
    413: ("payload_too_large", "The request is too large."),
    415: ("unsupported_media_type", "The content type is not supported."),
    422: ("unprocessable", "The request could not be processed."),
    429: ("rate_limited", "Too many requests."),
    503: ("dependency_unavailable", "A required dependency is unavailable."),
}


def install_exception_handlers(app: FastAPI) -> None:
    app.add_exception_handler(AppError, app_error_handler)  # type: ignore[arg-type]
    app.add_exception_handler(RequestValidationError, validation_error_handler)  # type: ignore[arg-type]
    app.add_exception_handler(StarletteHTTPException, http_exception_handler)  # type: ignore[arg-type]
    app.add_exception_handler(Exception, unhandled_exception_handler)


async def app_error_handler(request: Request, exc: AppError) -> JSONResponse:
    return JSONResponse(
        status_code=exc.status_code,
        content=_body(request, exc.code, exc.public_message, exc.details),
    )


async def validation_error_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
    details: list[dict[str, str]] = []
    for error in exc.errors():
        location = [
            str(part)
            for part in error.get("loc", [])
            if part not in {"body", "query", "path", "header"}
        ]
        details.append(
            {
                "field": ".".join(location) or "request",
                "issue": str(error.get("type", "invalid")),
            }
        )
    return JSONResponse(
        status_code=400,
        content=_body(request, "validation_error", "The request is invalid.", details),
    )


async def http_exception_handler(request: Request, exc: StarletteHTTPException) -> JSONResponse:
    code, message = _HTTP_ERRORS.get(
        exc.status_code,
        ("internal_error", "The request could not be completed."),
    )
    return JSONResponse(status_code=exc.status_code, content=_body(request, code, message))


async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    logger.exception(
        "Unhandled request error",
        extra={"error_type": type(exc).__name__, "stage": "http"},
    )
    return JSONResponse(
        status_code=500,
        content=_body(request, "internal_error", "The request could not be completed."),
    )


def _body(
    request: Request,
    code: str,
    message: str,
    details: list[dict[str, object]] | None = None,
) -> dict[str, object]:
    request_id = getattr(request.state, "request_id", None) or request_id_var.get() or "unknown"
    return {
        "error": {
            "code": code,
            "message": message,
            "request_id": request_id,
            "details": details or [],
        }
    }
