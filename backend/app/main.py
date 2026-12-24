"""FastAPI application entrypoint."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress
from typing import Any

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.config import get_settings
from app.db import init_db, make_engine
from app.routes import scans
from app.routes.attacks import router as items_router
from app.routes.charts import router as charts_router
from app.routes.reports import router as reports_router
from app.routes.runs import router as runs_router
from app.routes.targets import router as targets_router
from app.runner.store import HARNESS_VERSION
from app.scan.db import init_scan_db, make_scan_engine
from app.scan.queue import ScanQueue, mark_interrupted_scans

# The only writes the scan service accepts (Extension 1, Step S1.2).
SCAN_SERVICE_WRITES = {("POST", "/scans"), ("POST", "/scans/import")}


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Initialize SQLite tables, and in scan-service mode run the scan worker."""
    engine = make_engine()
    if not get_settings().research_read_only:
        init_db(engine)
    if not get_settings().scan_service:
        yield
        return

    scan_engine = make_scan_engine()
    init_scan_db(scan_engine)
    mark_interrupted_scans(scan_engine)
    app.state.scan_queue = ScanQueue(scan_engine)
    worker = asyncio.create_task(app.state.scan_queue.run())
    try:
        yield
    finally:
        worker.cancel()
        with suppress(asyncio.CancelledError):
            await worker
        scan_engine.dispose()


def create_app() -> FastAPI:
    """Construct and configure the FastAPI application."""
    application = FastAPI(
        title="CanaryLab API",
        version="0.1.0",
        description="Reliability and security scanner for small tool-using agents.",
        lifespan=lifespan,
    )
    application.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    settings = get_settings()
    read_only = settings.read_only

    if read_only:

        @application.middleware("http")
        async def reject_writes(request: Request, call_next):  # type: ignore[no-untyped-def]
            """Read-only deploy: every mutating request is refused before routing."""
            if request.method not in ("GET", "HEAD", "OPTIONS"):
                return JSONResponse(
                    status_code=403,
                    content={"detail": "Read-only deployment: write operations are disabled."},
                )
            return await call_next(request)

    if settings.scan_service:

        @application.middleware("http")
        async def reject_non_scan_writes(request: Request, call_next):  # type: ignore[no-untyped-def]
            """Scan service: every mutating request except the two scan writes is refused."""
            if (
                request.method not in ("GET", "HEAD", "OPTIONS")
                and (request.method, request.url.path) not in SCAN_SERVICE_WRITES
            ):
                return JSONResponse(
                    status_code=403,
                    content={"detail": "Scan service: only scans can be submitted here."},
                )
            return await call_next(request)

    @application.get("/health")
    def health() -> dict[str, Any]:
        info: dict[str, Any] = {
            "status": "ok",
            "version": application.version,
            "harness_version": HARNESS_VERSION,
            "read_only": read_only,
        }
        if settings.scan_service:
            info["scan_queue"] = application.state.scan_queue.counts()
        return info

    application.include_router(targets_router)
    application.include_router(items_router)
    application.include_router(runs_router)
    application.include_router(reports_router)
    application.include_router(charts_router)
    if settings.scan_service:
        application.include_router(scans.router)

    return application


app = create_app()
