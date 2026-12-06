"""FastAPI application factory."""

from __future__ import annotations

import logging
import time
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text

from acf.api.routers import (
    access,
    cloud,
    github,
    integrations,
    mcp,
    organizations,
    reports,
    reviews,
    slack,
    tickets,
    workspaces,
)
from acf.config import get_settings
from acf.db import dispose_engine, sessionmaker
from acf.errors import install_error_handlers
from acf.logging import configure_logging, org_id_var, request_id_var
from acf.ratelimit import RateLimiter

log = logging.getLogger("acf.http")


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging(settings.log_level)
    limiter = RateLimiter(settings.redis_url, settings.rate_limit_per_minute)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        try:  # resume rate-limited cloud-options retries that a restart interrupted
            from acf.domains.review.engine import resume_cloud_retries

            resumed = await resume_cloud_retries()
            if resumed:
                log.info("resumed %d cloud options retries", resumed)
        except Exception:
            log.exception("could not resume cloud options retries")
        yield
        await limiter.close()
        await dispose_engine()

    app = FastAPI(
        title=f"{settings.brand_name} API",
        version="0.1.0",
        lifespan=lifespan,
        docs_url="/api/docs",
        openapi_url="/api/v1/openapi.json",
    )
    install_error_handlers(app)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["Authorization", "Content-Type", "Idempotency-Key", "X-Organization-Id", "X-Request-ID"],
        expose_headers=["X-Request-ID", "Retry-After", "Idempotent-Replayed"],
    )

    @app.middleware("http")
    async def request_context(request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
        rid = request.headers.get("x-request-id") or uuid.uuid4().hex
        if len(rid) > 64:
            rid = uuid.uuid4().hex
        request_id_var.set(rid)
        org_id_var.set(None)
        started = time.perf_counter()
        limited = await limiter.check(request)
        response = limited if limited is not None else await call_next(request)
        response.headers["X-Request-ID"] = rid
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Cache-Control"] = response.headers.get("Cache-Control", "no-store")
        log.info(
            "request",
            extra={
                "fields": {
                    "method": request.method,
                    "path": request.url.path,
                    "status": response.status_code,
                    "duration_ms": round((time.perf_counter() - started) * 1000, 1),
                }
            },
        )
        return response

    @app.get("/health/live", tags=["health"])
    async def live() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/health/ready", tags=["health"])
    async def ready() -> dict[str, str]:
        async with sessionmaker()() as s:
            await s.execute(text("SELECT 1"))
        return {"status": "ready", "redis": "ok" if await limiter.healthy() else "unavailable"}

    for r in (
        organizations.router,
        access.router,
        workspaces.router,
        reviews.router,
        reports.router,
        integrations.router,
        github.router,
        slack.router,
        tickets.router,
        cloud.router,
        mcp.router,
    ):
        app.include_router(r)
    return app


app = create_app()
