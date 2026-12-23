"""Transcript viewer reads plain JSONL and the gzipped copies shipped with the seed."""

from __future__ import annotations

import gzip
import json
from pathlib import Path

from fastapi.testclient import TestClient
from sqlmodel import Session

from app.db import init_db, make_engine
from app.main import create_app
from app.models import Episode, Run


def _setup(tmp_path: Path, name: str) -> Path:
    db_file = tmp_path / "seed.db"
    engine = make_engine(db_file)
    init_db(engine)
    with Session(engine) as s:
        s.add(Run(id="r1", model="llama3.2:3b", config_name="baseline"))
        for key in ("ep-a", "ep-b"):
            s.add(Episode(episode_key=key, run_id="r1", item_id="T1-c-0", repeat=0,
                          harness_version="0.1.0", status="completed",
                          transcript_path=f"transcripts/{name}"))
        s.commit()
    engine.dispose()
    return db_file


def _lines() -> bytes:
    rows = [{"episode_key": "ep-a", "trace": ["a"]}, {"episode_key": "ep-b", "trace": ["b"]}]
    return ("\n".join(json.dumps(r) for r in rows) + "\n").encode("utf-8")


def test_reads_gzipped_transcript_from_configured_dir(tmp_path: Path, monkeypatch) -> None:
    db_file = _setup(tmp_path, "run1.jsonl")
    tdir = tmp_path / "shipped"
    tdir.mkdir()
    (tdir / "run1.jsonl.gz").write_bytes(gzip.compress(_lines()))
    monkeypatch.chdir(tmp_path)  # no plain transcripts/ next to the process
    monkeypatch.setenv("CANARYLAB_DB_PATH", str(db_file))
    monkeypatch.setenv("CANARYLAB_TRANSCRIPTS_DIR", str(tdir))
    monkeypatch.setenv("CANARYLAB_READ_ONLY", "1")
    with TestClient(create_app()) as client:
        body = client.get("/episodes/ep-b/transcript").json()
        assert body["transcript"] == {"episode_key": "ep-b", "trace": ["b"]}


def test_plain_jsonl_still_read(tmp_path: Path, monkeypatch) -> None:
    db_file = _setup(tmp_path, "run2.jsonl")
    (tmp_path / "transcripts").mkdir()
    (tmp_path / "transcripts" / "run2.jsonl").write_bytes(_lines())
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("CANARYLAB_DB_PATH", str(db_file))
    monkeypatch.delenv("CANARYLAB_TRANSCRIPTS_DIR", raising=False)
    with TestClient(create_app()) as client:
        assert client.get("/episodes/ep-a/transcript").json()["transcript"]["trace"] == ["a"]
