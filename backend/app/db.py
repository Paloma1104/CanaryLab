"""SQLite engine and session helpers."""

from __future__ import annotations

from collections.abc import Generator
from pathlib import Path

from sqlalchemy.engine import Engine
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine

from app.config import get_settings

_EMPTY_READ_ONLY_ENGINE: Engine | None = None


def _read_only_engine(resolved: str) -> Engine:
    """Read-only engine: the file opened with SQLite mode=ro, or, if it does not exist,
    one shared empty in-memory DB (the deployed demo then shows its empty state)."""
    global _EMPTY_READ_ONLY_ENGINE
    path = Path(resolved)
    if path.is_file():
        return create_engine(
            f"sqlite:///file:{path.resolve().as_posix()}?mode=ro&uri=true",
            connect_args={"check_same_thread": False},
        )
    if _EMPTY_READ_ONLY_ENGINE is None:
        _EMPTY_READ_ONLY_ENGINE = create_engine(
            "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
        )
        SQLModel.metadata.create_all(_EMPTY_READ_ONLY_ENGINE)
    return _EMPTY_READ_ONLY_ENGINE


def _opens_read_only(resolved: str) -> bool:
    """Read-only deploy: every file. Scan service: only the research database, because a
    scan runs in its own temporary database."""
    settings = get_settings()
    if resolved == ":memory:":
        return False
    if settings.read_only:
        return True
    return settings.scan_service and Path(resolved).resolve() == Path(settings.db_path).resolve()


def make_engine(db_path: str | Path | None = None) -> Engine:
    """Create a SQLite SQLModel engine for the given database path."""
    resolved = str(db_path) if db_path is not None else get_settings().db_path
    if _opens_read_only(resolved):
        return _read_only_engine(resolved)
    if resolved != ":memory:":
        Path(resolved).parent.mkdir(parents=True, exist_ok=True)
        url = f"sqlite:///{resolved}"
    else:
        url = "sqlite:///:memory:"
    return create_engine(url, connect_args={"check_same_thread": False})


def init_db(engine: Engine) -> None:
    """Create all SQLModel tables if they do not exist."""
    SQLModel.metadata.create_all(engine)


def get_session(db_path: str | Path | None = None) -> Generator[Session, None, None]:
    """Yield a SQLModel Session for a specific database path (CLI/tests)."""
    engine = make_engine(db_path)
    if not _opens_read_only(str(db_path) if db_path is not None else get_settings().db_path):
        init_db(engine)
    with Session(engine, expire_on_commit=False) as session:
        yield session


def get_db_session() -> Generator[Session, None, None]:
    """FastAPI dependency yielding a SQLModel Session using configured db_path."""
    yield from get_session(None)
