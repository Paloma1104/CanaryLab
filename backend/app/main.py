"""FastAPI application entrypoint."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.config import get_settings
from app.db import init_db, make_engine
from app.routes.attacks import router as items_router
from app.routes.charts import router as charts_router
from app.routes.reports import router as reports_router
from app.routes.runs import router as runs_router
from app.routes.targets import router as targets_router
from app.runner.store import HARNESS_VERSION


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Initialize SQLite tables on application startup."""
    engine = make_engine()
    if not get_settings().read_only:
        init_db(engine)
    yield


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

    read_only = get_settings().read_only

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

    @application.get("/health")
    def health() -> dict[str, str | bool]:
        return {
            "status": "ok",
            "version": application.version,
            "harness_version": HARNESS_VERSION,
            "read_only": read_only,
        }

    application.include_router(targets_router)
    application.include_router(items_router)
    application.include_router(runs_router)
    application.include_router(reports_router)
    application.include_router(charts_router)

    return application


app = create_app()
