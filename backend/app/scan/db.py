"""Engine and session for scans.db, separate from canarylab.db (Step S1.1)."""

from __future__ import annotations

from pathlib import Path

from sqlalchemy.engine import Engine
from sqlmodel import create_engine

from app.scan.models import ScanBase

DEFAULT_SCAN_DB = "scans.db"


def make_scan_engine(db_path: str | Path | None = None) -> Engine:
    """Create the engine for scans.db (in the working directory unless a path is given)."""
    path = Path(db_path or DEFAULT_SCAN_DB)
    return create_engine(
        f"sqlite:///{path.as_posix()}", connect_args={"check_same_thread": False}
    )


def init_scan_db(engine: Engine) -> None:
    """Create the scan tables if they do not exist."""
    ScanBase.metadata.create_all(engine)
