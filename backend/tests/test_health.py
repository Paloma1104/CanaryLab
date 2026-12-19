"""Tests for Phase 1 Step 1.1: FastAPI /health and SQLModel table initialization."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import inspect

from app.db import init_db, make_engine
from app.main import create_app


def test_health_endpoint(tmp_path: Path, monkeypatch) -> None:
    """GET /health returns 200 ok and initializes SQLite tables."""
    db_file = tmp_path / "api_test.db"
    monkeypatch.setenv("CANARYLAB_DB_PATH", str(db_file))
    application = create_app()
    with TestClient(application) as client:
        resp = client.get("/health")
        assert resp.status_code == 200
        body = resp.json()
        assert body["status"] == "ok"
        assert "harness_version" in body

    engine = make_engine(db_file)
    init_db(engine)
    tables = set(inspect(engine).get_table_names())
    assert {"target", "item", "run", "episode"}.issubset(tables)
