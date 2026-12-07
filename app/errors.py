"""One error format for the whole API.

FastAPI's built-in errors come in different shapes:
    404 / 401 / 403 ...   {"detail": "Post not found"}
    422 validation        {"detail": [{"loc": [...], "msg": ..., "type": ...}]}
    500 crash             plain text "Internal Server Error"

These handlers catch each kind and turn it into the shape defined by
ErrorResponse in schemas.py:

    {"message": "...", "error": {"code": "...", "details": [...]}}

Endpoints don't need to change: keep raising HTTPException as usual,
and the handlers below reshape it on the way out.
"""

import logging

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.schemas import ErrorBody, ErrorDetail, ErrorResponse

logger = logging.getLogger(__name__)

# Machine-readable codes, so frontend code can do `if (code === "conflict")`
# instead of comparing human-readable messages, which may change.
ERROR_CODES = {
    400: "bad_request",
    401: "unauthorized",
    403: "forbidden",
    404: "not_found",
    405: "method_not_allowed",
    409: "conflict",
    422: "validation_error",
    429: "too_many_requests",
    500: "internal_error",
}


def error_response(
    status_code: int,
    message: str,
    details: list[ErrorDetail] | None = None,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    body = ErrorResponse(
        message=message,
        error=ErrorBody(code=ERROR_CODES.get(status_code, "error"), details=details or []),
    )
    return JSONResponse(status_code=status_code, content=body.model_dump(), headers=headers)


async def http_exception_handler(request: Request, exc: StarletteHTTPException) -> JSONResponse:
    """Every `raise HTTPException(...)`, plus FastAPI's own 404 for unknown
    URLs and 405 for wrong methods (e.g. PUT where only PATCH exists)."""
    message = exc.detail if isinstance(exc.detail, str) else "Request failed"
    # Keep headers like `WWW-Authenticate: Bearer` that 401s must send.
    return error_response(exc.status_code, message, headers=getattr(exc, "headers", None))


async def validation_exception_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
    """Bad input: missing fields, wrong types, too-short titles, etc."""
    details = []
    for err in exc.errors():
        # err["loc"] is a path like ("body", "title") or ("query", "limit").
        location, *path = [str(part) for part in err["loc"]]
        details.append(
            ErrorDetail(
                field=".".join(path) or None,  # ("body",) alone -> no field
                location=location,
                message=err["msg"],
            )
        )
    return error_response(status.HTTP_422_UNPROCESSABLE_CONTENT, "Request validation failed", details)


async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    """A bug or crash we didn't plan for.

    The client only gets a generic message: details like file paths or SQL
    could help an attacker. The full traceback goes to the server log,
    where you can read it.
    """
    logger.exception("Unhandled error on %s %s", request.method, request.url.path)
    return error_response(status.HTTP_500_INTERNAL_SERVER_ERROR, "Something went wrong on our side")


async def catch_unhandled_exceptions(request: Request, call_next):
    """Turn crashes into our 500 JSON *inside* the middleware stack.

    Why not just app.add_exception_handler(Exception, ...)? Starlette runs
    that handler in its outermost layer, OUTSIDE the CORS middleware. The
    500 response then has no CORS headers, so the browser hides it and
    reports a "CORS error" instead, which sends you debugging the wrong
    thing. Catching the error here means CORS still adds its headers.
    (main.py must add CORSMiddleware AFTER this, so CORS wraps it.)
    """
    try:
        return await call_next(request)
    except Exception as exc:
        return await unhandled_exception_handler(request, exc)


def register_error_handlers(app: FastAPI) -> None:
    # Starlette's HTTPException (not FastAPI's subclass), so the built-in
    # 404/405 responses for unknown routes are caught too.
    app.add_exception_handler(StarletteHTTPException, http_exception_handler)
    app.add_exception_handler(RequestValidationError, validation_exception_handler)
    app.middleware("http")(catch_unhandled_exceptions)


# Tells /docs what errors look like (otherwise it shows FastAPI's default
# 422 shape, which this API never returns). Passed to FastAPI(responses=...).
ERROR_RESPONSES_DOC = {
    422: {"model": ErrorResponse, "description": "Validation error"},
}
