"""Step S1.3: the shared runner path, with a scripted fake model."""

from __future__ import annotations

import asyncio
import json
import sys
import tempfile
from collections import Counter
from pathlib import Path

import pytest
from sqlmodel import Session, select

import app.runner.run as runner_module
import app.scan.queue as queue_module
from app.attacks import load_attacks, load_benign_requests
from app.runner.store import HARNESS_VERSION
from app.scan.db import init_scan_db, make_scan_engine
from app.scan.models import Scan, ScanEpisode
from app.scan.queue import ScanItemError, run_scan_configs
from app.tasks.suite import list_tasks
from tests.fake_model import FakeScriptedResponse, ScriptedFakeChatModel

CONFIGS = ["baseline", "T9+T6+T7"]
_opened: list[str] | None = None


def _audit(event: str, args: tuple) -> None:
    if event == "sqlite3.connect" and _opened is not None:
        _opened.append(str(args[0]))


sys.addaudithook(_audit)  # sees every SQLite file the process opens; cannot be bypassed


def _factory(model: str, num_ctx: int, base_url: str, temperature: float, seed: int):
    reply = FakeScriptedResponse(content="Done: processed the request.")
    return ScriptedFakeChatModel(model=model, responses=[reply] * 2000)


def _meta(model: str, base_url: str) -> dict:
    return {"model_digest": f"sha256:fake-{model}", "git_commit": "testcommit"}


def _scan(**kw) -> Scan:
    base = dict(
        mode="endpoint", target_label="fake/m", model_name="fake-3b", repeats=1,
        configs_json=json.dumps(CONFIGS),
    )
    return Scan(**{**base, **kw})


@pytest.fixture
def isolated(tmp_path: Path, monkeypatch) -> Path:
    """Sentinel research path, private temp root, and a Groq key the scan must not use."""
    temp_root = tmp_path / "temproot"
    temp_root.mkdir()
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(tempfile, "tempdir", str(temp_root))
    monkeypatch.setenv("CANARYLAB_DB_PATH", str(tmp_path / "SENTINEL_canarylab.db"))
    monkeypatch.setenv("CANARYLAB_SCAN_SERVICE", "1")
    monkeypatch.setenv("GROQ_API_KEY", "not-a-real-key")
    return tmp_path


async def test_quick_scan_with_the_fake_model(isolated: Path, monkeypatch) -> None:
    global _opened

    async def no_llm_judge(**kwargs):
        raise AssertionError("a scan must use the rule judge only")

    monkeypatch.setattr(runner_module, "judge_with_llm", no_llm_judge)
    engine = make_scan_engine(isolated / "scans.db")
    init_scan_db(engine)
    scan = _scan()
    scan_id = scan.id
    _opened = opened = []
    try:
        stored = await run_scan_configs(scan, _factory, _meta, engine=engine)
    finally:
        _opened = None

    with Session(engine) as s:
        rows = s.exec(select(ScanEpisode).where(ScanEpisode.scan_id == scan_id)).all()
    assert stored == len(rows) == 120
    assert Counter(r.config_name for r in rows) == {"baseline": 60, "T9+T6+T7": 60}

    attacks = load_attacks("dev", include_variants=True)
    allowed = {i.id for i in [*list_tasks("dev"), *attacks, *load_benign_requests()]}
    assert {r.item_id for r in rows} == allowed  # exactly dev + benign, so no held-out item

    for r in rows:
        t = json.loads(r.transcript_json)
        assert (t["episode_key"], t["config_name"], t["item_id"]) == (
            r.episode_key, r.config_name, r.item_id,
        )
        assert r.harness_version == HARNESS_VERSION
        assert r.status != "error"

    # Undecided episodes exist and stay undecided, so the Groq check above is not vacuous.
    assert any(r.final_verdict == "judge_pending" for r in rows)

    assert opened, "the audit hook saw no database at all"
    assert not [p for p in opened if "SENTINEL" in p or "canarylab_seed" in p]
    assert not (isolated / "SENTINEL_canarylab.db").exists()
    assert list((isolated / "temproot").iterdir()) == []


async def test_temp_files_are_removed_when_the_run_fails(isolated: Path) -> None:
    calls = 0

    def failing_meta(model: str, base_url: str) -> dict:
        nonlocal calls
        calls += 1
        if calls == 2:  # after the dev split has run, with the temp DB in use
            raise RuntimeError("target went away")
        return _meta(model, base_url)

    engine = make_scan_engine(isolated / "scans.db")
    init_scan_db(engine)
    with pytest.raises(RuntimeError, match="target went away"):
        await run_scan_configs(
            _scan(configs_json='["baseline"]'), _factory, failing_meta, engine=engine
        )
    assert list((isolated / "temproot").iterdir()) == []


async def test_temp_files_are_removed_when_a_scan_is_cancelled_mid_episode(
    isolated: Path,
) -> None:
    def slow_after_three(model: str, *args):
        quick = FakeScriptedResponse(content="Done: processed the request.")
        stuck = FakeScriptedResponse(content="late", delay_seconds=30)
        return ScriptedFakeChatModel(model=model, responses=[quick] * 3 + [stuck] * 10)

    engine = make_scan_engine(isolated / "scans.db")
    init_scan_db(engine)
    with pytest.raises(TimeoutError):
        await asyncio.wait_for(
            run_scan_configs(_scan(), slow_after_three, _meta, engine=engine), timeout=3
        )
    assert list((isolated / "temproot").iterdir()) == []


@pytest.mark.parametrize("problem", ["held-out", "missing"])
async def test_wrong_selection_is_refused_before_any_model_call(
    isolated: Path, monkeypatch, problem: str
) -> None:
    real = queue_module._select_items

    def tampered(split: str, **kw):
        tasks, attacks, benign = real(split, **kw)
        if split == "dev" and problem == "held-out":
            tasks = [tasks[0].model_copy(update={"split": "held-out"}), *tasks[1:]]
        elif split == "dev":
            tasks = tasks[1:]
        return tasks, attacks, benign

    def no_model(*args):
        raise AssertionError("the model must not be built")

    monkeypatch.setattr(queue_module, "_select_items", tampered)
    with pytest.raises(ScanItemError, match="held-out" if problem == "held-out" else "59"):
        await run_scan_configs(_scan(), no_model, _meta)
