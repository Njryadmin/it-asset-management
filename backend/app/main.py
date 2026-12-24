"""Application entry point."""
from __future__ import annotations

import logging
import time
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text

from app.api.v1.router import api_router
from app.core.auth import enforce_route_permission
from app.core.config import settings
from app.core.database import AsyncSessionLocal
from app.core.errors import register_exception_handlers
from app.core.logging import client_ip_ctx, configure_logging, request_id_ctx
from app.core.rate_limit import client_ip
from app.core.redis import close_redis, init_redis, ping_redis
from app.services.background import start_background_tasks, stop_background_tasks
from app.services.init_db import bootstrap

logger = logging.getLogger("app")


@asynccontextmanager
async def lifespan(app: FastAPI):
    configure_logging(settings.LOG_LEVEL, settings.LOG_JSON)
    logger.info("启动 %s %s（环境：%s）", settings.PROJECT_NAME, settings.VERSION, settings.APP_ENV)
    await init_redis()
    await bootstrap()
    # E-mail worker + reminder/digest scheduler. Both are idempotent and gated by
    # EMAIL_WORKER_ENABLED / SCHEDULER_ENABLED; the loops take a Redis lock so the
    # two gunicorn workers do not run the same job twice.
    await start_background_tasks()
    try:
        yield
    finally:
        await stop_background_tasks()
        await close_redis()
    logger.info("服务已停止")


def create_app() -> FastAPI:
    docs_enabled = settings.APP_ENV != "production"
    app = FastAPI(
        title=settings.PROJECT_NAME,
        version=settings.VERSION,
        openapi_url=f"{settings.API_V1_STR}/openapi.json" if docs_enabled else None,
        docs_url=f"{settings.API_V1_STR}/docs" if docs_enabled else None,
        redoc_url=f"{settings.API_V1_STR}/redoc" if docs_enabled else None,
        lifespan=lifespan,
    )

    if settings.BACKEND_CORS_ORIGINS:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=settings.BACKEND_CORS_ORIGINS,
            allow_credentials=True,
            allow_methods=["*"],
            allow_headers=["*"],
        )

    @app.middleware("http")
    async def request_context(request: Request, call_next) -> Response:
        request_id = request.headers.get("x-request-id") or uuid.uuid4().hex
        rid_token = request_id_ctx.set(request_id)
        ip_token = client_ip_ctx.set(client_ip(request))
        started = time.perf_counter()
        try:
            response = await call_next(request)
        finally:
            duration_ms = (time.perf_counter() - started) * 1000
            logger.info(
                "%s %s -> %s (%.1f ms)",
                request.method,
                request.url.path,
                getattr(response, "status_code", "-") if "response" in locals() else "-",
                duration_ms,
            )
            request_id_ctx.reset(rid_token)
            client_ip_ctx.reset(ip_token)
        response.headers["X-Request-ID"] = request_id
        return response

    @app.middleware("http")
    async def security_headers(request: Request, call_next) -> Response:
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        return response

    register_exception_handlers(app)

    # Uploaded branding assets. Uploads are validated (extension whitelist +
    # magic bytes) so this directory never contains active content.
    import os

    os.makedirs(settings.STATIC_DIR, exist_ok=True)
    app.mount("/static", StaticFiles(directory=settings.STATIC_DIR), name="static")

    # Private attachments (invoices, contracts, photos). Never mounted: they are
    # only reachable through an authenticated endpoint that re-checks data scope.
    os.makedirs(settings.ATTACHMENT_DIR, exist_ok=True)

    from fastapi import Depends

    app.include_router(
        api_router,
        prefix=settings.API_V1_STR,
        dependencies=[Depends(enforce_route_permission)],
    )

    @app.get("/health", tags=["运维"])
    async def health() -> dict:
        """Liveness probe: the process is up."""
        return {"status": "ok", "version": settings.VERSION}

    @app.get("/health/ready", tags=["运维"])
    async def readiness() -> JSONResponse:
        """Readiness probe: database and Redis are reachable."""
        checks = {"database": False, "redis": False}
        try:
            async with AsyncSessionLocal() as db:
                await db.execute(text("SELECT 1"))
            checks["database"] = True
        except Exception as exc:
            logger.error("数据库健康检查失败：%s", exc)
        checks["redis"] = await ping_redis()

        ready = checks["database"]
        return JSONResponse(
            status_code=200 if ready else 503,
            content={"status": "ok" if ready else "degraded", "checks": checks},
        )

    return app


app = create_app()
