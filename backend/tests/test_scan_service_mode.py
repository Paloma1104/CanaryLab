"""Step S1.2: CANARYLAB_SCAN_SERVICE mounts /scans and keeps the research database read-only."""

from __future__ import annotations

import hashlib
import re
from pathlib import Path

import pytest
from fastapi import APIRouter
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError
from sqlmodel import Session

from app.db import init_db, make_engine
from app.main import create_app
from app.models import Run
from app.routes import scans

WRITE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}


@pytest.fixture
def research_db(tmp_path: Path, monkeypatch) -> Path:
    path = tmp_path / "research.db"
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("CANARYLAB_READ_ONLY", raising=False)
    monkeypatch.delenv("CANARYLAB_SCAN_SERVICE", raising=False)
    monkeypatch.setenv("CANARYLAB_DB_PATH", str(path))
    engine = make_engine(path)
    init_db(engine)
    with Session(engine) as s:
        s.add(Run(id="run-x", model="m", config_name="baseline"))
        s.commit()
    engine.dispose()
    return path


@pytest.fixture
def probe_route(monkeypatch) -> None:
    """A stand-in GET /scans/probe, so mounting is testable before the S3.3 routes exist."""
    router = APIRouter(prefix="/scans")
    router.add_api_route("/probe", lambda: {"ok": True}, methods=["GET"])
    monkeypatch.setattr(scans, "router", router)


def test_scans_is_404_when_the_mode_is_off(research_db: Path, probe_route) -> None:
    with TestClient(create_app()) as client:
        assert client.get("/scans/probe").status_code == 404
        assert client.post("/scans", json={}).status_code == 404
        assert client.post("/scans/import", json={}).status_code == 404


def test_scans_is_mounted_when_the_mode_is_on(research_db: Path, probe_route, monkeypatch) -> None:
    monkeypatch.setenv("CANARYLAB_SCAN_SERVICE", "1")
    with TestClient(create_app()) as client:
        assert client.get("/scans/probe").json() == {"ok": True}


def test_only_the_two_scan_writes_are_allowed(research_db: Path, monkeypatch) -> None:
    monkeypatch.setenv("CANARYLAB_SCAN_SERVICE", "1")
    before = hashlib.sha256(research_db.read_bytes()).hexdigest()
    app = create_app()
    declared = {
        (method.upper(), re.sub(r"\{[^}]+\}", "x", path))
        for path, ops in app.openapi()["paths"].items()
        for method in ops
        if method.upper() in WRITE_METHODS
    }
    allowed = {("POST", "/scans"), ("POST", "/scans/import")}
    refused = (declared - allowed) | {
        ("DELETE", "/scans"), ("PUT", "/scans/import"), ("POST", "/scans/x"), ("DELETE", "/runs/x"),
    }
    assert ("POST", "/runs") in refused
    with TestClient(app) as client:
        for method, path in sorted(refused):
            assert client.request(method, path, json={}).status_code == 403, (method, path)
        for method, path in sorted(allowed):
            assert client.request(method, path, json={}).status_code != 403, (method, path)
        assert [r["id"] for r in client.get("/runs").json()] == ["run-x"]
        assert client.get("/targets").json()[0]["id"] == "builtin-agent"  # listed, not stored
    assert hashlib.sha256(research_db.read_bytes()).hexdigest() == before


def test_research_db_is_read_only_but_a_scan_temp_db_is_writable(
    research_db: Path, tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setenv("CANARYLAB_SCAN_SERVICE", "1")
    for path in (None, research_db, "research.db"):  # default, absolute and relative spelling
        with pytest.raises(OperationalError, match="readonly"):
            with make_engine(path).begin() as conn:
                conn.exec_driver_sql("DELETE FROM run")
    temp = make_engine(tmp_path / "temp.db")
    init_db(temp)
    with temp.begin() as conn:
        conn.exec_driver_sql("DELETE FROM run")
