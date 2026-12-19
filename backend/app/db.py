"""SQLite engine and session helpers."""

from __future__ import annotations

from collections.abc import Generator
from pathlib import Path

from sqlalchemy.engine import Engine
from sqlmodel import Session, SQLModel, create_engine

from app.config import get_settings


def make_engine(db_path: str | Path | None = None) -> Engine:
    """Create a SQLite SQLModel engine for the given database path."""
    resolved = str(db_path) if db_path is not None else get_settings().db_path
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
    init_db(engine)
    with Session(engine, expire_on_commit=False) as session:
        yield session


def get_db_session() -> Generator[Session, None, None]:
    """FastAPI dependency yielding a SQLModel Session using configured db_path."""
    yield from get_session(None)
