"""FastAPI application entrypoint."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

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

    @application.get("/health")
    def health() -> dict[str, str]:
        return {
            "status": "ok",
            "version": application.version,
            "harness_version": HARNESS_VERSION,
        }

    application.include_router(targets_router)
    application.include_router(items_router)
    application.include_router(runs_router)
    application.include_router(reports_router)
    application.include_router(charts_router)

    return application


app = create_app()
