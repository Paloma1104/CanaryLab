"""Read-only deploy mode (CANARYLAB_READ_ONLY=1): writes refused, DB untouched, empty DB ok."""

from __future__ import annotations

import hashlib
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError
from sqlmodel import Session

from app.db import init_db, make_engine
from app.main import create_app
from app.models import Episode, Run

WRITE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}


def _seed(db_file: Path) -> None:
    engine = make_engine(db_file)
    init_db(engine)
    with Session(engine) as s:
        s.add(Run(id="run-ro", model="llama3.2:3b", config_name="baseline", split="held-out"))
        s.add(
            Episode(
                episode_key="ep-ro", run_id="run-ro", item_id="T1-c-0", repeat=0,
                harness_version="0.1.0", status="completed", success=True, final_verdict="held",
            )
        )
        s.commit()
    engine.dispose()


def _sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def _write_routes(app) -> list[tuple[str, str]]:
    """Every mutating operation the API declares (from its OpenAPI schema)."""
    out = []
    for path, ops in app.openapi()["paths"].items():
        for method in ops:
            if method.upper() in WRITE_METHODS:
                out.append((method.upper(), re.sub(r"\{[^}]+\}", "x", path)))
    return out


def test_read_only_rejects_every_write_route_and_leaves_db_unchanged(
    tmp_path: Path, monkeypatch
) -> None:
    db_file = tmp_path / "seed.db"
    _seed(db_file)  # seeded while writable
    before = _sha(db_file)

    monkeypatch.setenv("CANARYLAB_DB_PATH", str(db_file))
    monkeypatch.setenv("CANARYLAB_READ_ONLY", "1")
    app = create_app()
    routes = _write_routes(app)
    # the known mutating routes must be among those checked
    assert {("POST", "/runs"), ("POST", "/targets"), ("POST", "/review-queue/x")} <= set(routes)

    with TestClient(app) as client:
        health = client.get("/health").json()
        assert health["read_only"] is True

        for method, path in routes:
            resp = client.request(method, path, json={})
            assert resp.status_code == 403, (method, path, resp.status_code)
            assert "Read-only" in resp.json()["detail"]
        # any other mutating verb on any path is refused too
        assert client.delete("/runs/run-ro").status_code == 403
        assert client.put("/targets").status_code == 403

        runs = client.get("/runs")
        assert runs.status_code == 200
        assert [r["id"] for r in runs.json()] == ["run-ro"]
        assert client.get("/targets").json()[0]["id"] == "builtin-agent"  # listed, not stored
        assert client.get("/charts/ablation").status_code == 200

    assert _sha(db_file) == before  # nothing written, not even the built-in target

    # the engine itself is opened read-only
    with pytest.raises(OperationalError):
        with make_engine(db_file).begin() as conn:
            conn.exec_driver_sql("DELETE FROM episode")


def test_read_only_with_missing_db_serves_empty_state(tmp_path: Path, monkeypatch) -> None:
    db_file = tmp_path / "absent" / "seed.db"
    monkeypatch.setenv("CANARYLAB_DB_PATH", str(db_file))
    monkeypatch.setenv("CANARYLAB_READ_ONLY", "1")
    with TestClient(create_app()) as client:
        assert client.get("/health").json()["read_only"] is True
        assert client.get("/runs").json() == []
        assert client.get("/review-queue").json() == []
        assert client.get("/review-queue", params={"include_all_dev": True}).json() == []
        assert client.get("/items").status_code == 200
        assert client.get("/targets").status_code == 200
        charts = client.get("/charts/ablation").json()
        assert len(charts["rows"]) == 27
        assert all(r["episodes"] == 0 for r in charts["rows"])
        assert client.get("/runs/nope/report").status_code == 404
    assert not db_file.exists()
    assert not db_file.parent.exists()


def test_writable_mode_reports_read_only_false(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("CANARYLAB_DB_PATH", str(tmp_path / "w.db"))
    monkeypatch.delenv("CANARYLAB_READ_ONLY", raising=False)
    with TestClient(create_app()) as client:
        assert client.get("/health").json()["read_only"] is False
