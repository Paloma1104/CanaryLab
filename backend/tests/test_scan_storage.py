"""Step S1.1: scans.db tables, separate from the research database."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, SQLModel

from app.db import init_db, make_engine
from app.scan.db import init_scan_db, make_scan_engine
from app.scan.models import Scan, ScanEpisode, ScanQuota


def _tables(path: Path) -> set[str]:
    con = sqlite3.connect(path)
    try:
        return {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    finally:
        con.close()


def test_scan_and_research_tables_never_mix(tmp_path: Path) -> None:
    scan_engine = make_scan_engine(tmp_path / "scans.db")
    init_scan_db(scan_engine)
    research = make_engine(tmp_path / "research.db")
    init_db(research)
    assert _tables(tmp_path / "scans.db") == {"scan", "scanepisode", "scanquota"}
    assert _tables(tmp_path / "research.db") == {"target", "item", "run", "episode"}
    assert "scan" not in SQLModel.metadata.tables


def test_default_scan_db_is_scans_db_not_the_research_db(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("CANARYLAB_DB_PATH", str(tmp_path / "research.db"))
    init_scan_db(make_scan_engine())
    assert (tmp_path / "scans.db").is_file()
    assert not (tmp_path / "research.db").exists()


def test_scan_is_private_by_default_with_an_unguessable_id() -> None:
    a, b = (Scan(mode="endpoint", target_label="h/m", model_name="m") for _ in range(2))
    assert a.is_public is False  # decision D6
    assert a.status == "queued"
    assert len(a.id) == 32 and a.id != b.id


def test_same_episode_key_is_allowed_in_two_scans_but_not_twice_in_one(tmp_path: Path) -> None:
    engine = make_scan_engine(tmp_path / "scans.db")
    init_scan_db(engine)

    def row(scan_id: str) -> ScanEpisode:
        return ScanEpisode(
            scan_id=scan_id, episode_key="k", config_name="baseline", item_id="i",
            harness_version="0.1.0", transcript_json="{}",
        )

    with Session(engine) as s:
        s.add(row("a"))
        s.add(row("b"))
        s.add(ScanQuota(client_ip_hash="h", window_start="2026-12-24T00:00:00+00:00"))
        s.commit()
    with Session(engine) as s, pytest.raises(IntegrityError):
        s.add(row("a"))
        s.commit()
