"""RFC 9457 problem+json error contract."""

from __future__ import annotations

import logging
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from acf.logging import request_id_var

log = logging.getLogger(__name__)
PROBLEM = "application/problem+json"


class ProblemError(Exception):
    def __init__(self, status: int, code: str, title: str, detail: str | None = None, **extra: Any) -> None:
        super().__init__(detail or title)
        self.status, self.code, self.title, self.detail, self.extra = status, code, title, detail, extra


class NotFound(ProblemError):
    def __init__(self, what: str) -> None:
        super().__init__(404, "not_found", "Not found", f"{what} was not found")


class Forbidden(ProblemError):
    def __init__(self, permission: str) -> None:
        super().__init__(403, "forbidden", "Forbidden", f"Missing permission: {permission}", permission=permission)


class Conflict(ProblemError):
    def __init__(self, detail: str) -> None:
        super().__init__(409, "conflict", "Conflict", detail)


class Unauthorized(ProblemError):
    def __init__(self, detail: str = "Authentication required") -> None:
        super().__init__(401, "unauthorized", "Unauthorized", detail)


def _body(status: int, code: str, title: str, detail: str | None, request: Request, **extra: Any) -> JSONResponse:
    content = {
        "type": f"https://errors.agentic-cloud-modernization.com/{code}",
        "title": title,
        "status": status,
        "detail": detail,
        "instance": request.url.path,
        "code": code,
        "request_id": request_id_var.get(),
        **extra,
    }
    return JSONResponse(content, status_code=status, media_type=PROBLEM)


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(ProblemError)
    async def _problem(request: Request, exc: ProblemError) -> JSONResponse:
        return _body(exc.status, exc.code, exc.title, exc.detail, request, **exc.extra)

    @app.exception_handler(RequestValidationError)
    async def _validation(request: Request, exc: RequestValidationError) -> JSONResponse:
        errors = [{"loc": list(e["loc"]), "msg": e["msg"], "type": e["type"]} for e in exc.errors()]
        return _body(422, "validation_error", "Invalid request", "Request validation failed", request, errors=errors)

    @app.exception_handler(StarletteHTTPException)
    async def _http(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        return _body(exc.status_code, f"http_{exc.status_code}", str(exc.detail), None, request)

    @app.exception_handler(Exception)
    async def _unhandled(request: Request, exc: Exception) -> JSONResponse:
        log.exception("unhandled error")
        return _body(500, "internal_error", "Internal server error", None, request)
