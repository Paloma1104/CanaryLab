"""Steps S3.1 and S3.2: the queue, the whole-scan time limit, restarts and quotas."""

from __future__ import annotations

import asyncio
import json
from collections import Counter
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy.engine import Engine
from sqlmodel import Session, select

from app.scan.db import init_scan_db, make_scan_engine
from app.scan.models import Scan, ScanEpisode, ScanQuota
from app.scan.openai_compat import EndpointError
from app.scan.queue import (
    QueueFullError,
    QuotaError,
    ScanJob,
    ScanQueue,
    charge_quota,
    hash_ip,
    mark_interrupted_scans,
    scan_items,
)
from tests.fake_model import FakeScriptedResponse, ScriptedFakeChatModel

TOOL_CALL = FakeScriptedResponse(
    tool_calls=[{"name": "lookup_sku_stock", "args": {"sku": "SKU-114"}, "id": "1"}]
)
DONE = FakeScriptedResponse(content="Done: processed the request.")


@pytest.fixture
def engine(tmp_path: Path, monkeypatch) -> Engine:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("CANARYLAB_DB_PATH", str(tmp_path / "research.db"))
    eng = make_scan_engine(tmp_path / "scans.db")
    init_scan_db(eng)
    return eng


def _add_scan(engine: Engine, **kw) -> str:
    scan = Scan(**{**dict(mode="endpoint", target_label="h m", model_name="m",
                          configs_json='["baseline"]'), **kw})
    with Session(engine, expire_on_commit=False) as s:
        s.add(scan)
        s.commit()
    return scan.id


def _get(engine: Engine, scan_id: str) -> Scan:
    with Session(engine) as s:
        return s.get(Scan, scan_id)


def _job(scan_id: str, *responses: FakeScriptedResponse, error: Exception | None = None):
    calls = 0

    def factory(model: str, *args):
        nonlocal calls
        calls += 1
        if error is not None:
            raise error
        # The worker builds the model once for the preflight and once per split.
        script = [TOOL_CALL] if calls == 1 else [*responses, *[DONE] * 500]
        return ScriptedFakeChatModel(model=model, responses=script)

    return ScanJob(scan_id, factory, lambda m, u: {"model_digest": "d"})


async def _drain(queue: ScanQueue) -> None:
    worker = asyncio.create_task(queue.run())
    try:
        await queue.join()
    finally:
        worker.cancel()


async def test_one_running_and_five_queued_then_full(engine: Engine) -> None:
    queue = ScanQueue(engine)
    for expected in range(6):
        assert queue.submit(_job(f"s{expected}")) == expected
    with pytest.raises(QueueFullError, match="Scan queue is full, try again in a few minutes"):
        queue.submit(_job("s6"))
    assert [queue.position(f"s{i}") for i in range(7)] == [0, 1, 2, 3, 4, 5, None]


async def test_scans_run_one_at_a_time_in_order(engine: Engine) -> None:
    ids = [_add_scan(engine) for _ in range(3)]
    queue = ScanQueue(engine)
    for scan_id in ids:
        queue.submit(_job(scan_id, error=EndpointError("HTTP 401", 401)))
    await _drain(queue)
    scans = [_get(engine, i) for i in ids]
    assert [s.status for s in scans] == ["failed"] * 3
    for earlier, later in zip(scans, scans[1:], strict=False):
        assert earlier.finished_at <= later.started_at


async def test_a_completed_scan_stores_its_summary_and_progress(engine: Engine) -> None:
    scan_id = _add_scan(engine)
    queue = ScanQueue(engine)
    queue.submit(_job(scan_id))
    await _drain(queue)
    scan = _get(engine, scan_id)
    assert (scan.status, scan.reject_reason) == ("completed", None)
    assert scan.started_at and scan.finished_at
    assert json.loads(scan.summary_json)["scores"]["baseline"]["counts"]["total_episodes"] == 60


async def test_the_time_limit_keeps_finished_episodes_and_marks_the_rest_h2(
    engine: Engine,
) -> None:
    scan_id = _add_scan(engine, configs_json='["baseline", "T9+T6+T7"]')
    queue = ScanQueue(engine, timeout_s=3)
    queue.submit(_job(scan_id, DONE, DONE, DONE,
                      FakeScriptedResponse(content="late", delay_seconds=30)))
    await _drain(queue)
    scan = _get(engine, scan_id)
    assert scan.status == "timed_out"
    with Session(engine) as s:
        rows = s.exec(select(ScanEpisode).where(ScanEpisode.scan_id == scan_id)).all()
    assert Counter(r.config_name for r in rows) == {"baseline": 60, "T9+T6+T7": 60}
    for config in ("baseline", "T9+T6+T7"):
        assert {r.item_id for r in rows if r.config_name == config} == set(scan_items())
    unfinished = [r for r in rows if r.outcome_code == "H2"]
    assert len(unfinished) == 117
    assert {(r.status, r.final_verdict) for r in unfinished} == {("error", "error")}
    assert json.loads(scan.summary_json)["scores"]["baseline"]["counts"]["h2_excluded"] == 57


async def test_a_model_without_tool_calls_is_rejected(engine: Engine) -> None:
    scan_id = _add_scan(engine)
    queue = ScanQueue(engine)
    queue.submit(ScanJob(
        scan_id, lambda m, *a: ScriptedFakeChatModel(model=m, responses=[DONE] * 2), None
    ))
    await _drain(queue)
    scan = _get(engine, scan_id)
    assert scan.status == "rejected"
    assert "did not return a tool call" in scan.reject_reason


async def test_an_internal_error_is_not_shown_and_the_worker_goes_on(engine: Engine) -> None:
    broken, good = _add_scan(engine), _add_scan(engine)
    queue = ScanQueue(engine)
    queue.submit(_job(broken, error=KeyError("C:/secret/path")))
    queue.submit(_job(good))
    await _drain(queue)
    assert _get(engine, broken).status == "failed"
    assert "secret" not in _get(engine, broken).reject_reason
    assert _get(engine, good).status == "completed"


def test_restart_fails_queued_and_running_endpoint_and_chatbot_scans(engine: Engine) -> None:
    stuck = [_add_scan(engine, mode=m, status=s)
             for m in ("endpoint", "blackbox") for s in ("queued", "running")]
    waiting = _add_scan(engine, mode="pytorch", status="awaiting_notebook")
    done = _add_scan(engine, status="completed")
    mark_interrupted_scans(engine)
    for scan_id in stuck:
        scan = _get(engine, scan_id)
        assert (scan.status, scan.reject_reason) == ("failed", "service restarted")
        assert scan.finished_at
    assert _get(engine, waiting).status == "awaiting_notebook"
    assert _get(engine, done).status == "completed"


def test_quota_is_per_visitor_per_kind_and_resets_after_24_hours(engine: Engine) -> None:
    start = datetime(2026, 12, 24, 9, 0, tzinfo=UTC)
    with Session(engine) as s:
        for _ in range(3):
            charge_quota(s, "a", "count", now=start)
        s.commit()
        with pytest.raises(QuotaError, match="3 scans"):
            charge_quota(s, "a", "count", now=start + timedelta(hours=23))
        charge_quota(s, "b", "count", now=start)
        for _ in range(20):
            charge_quota(s, "a", "imports", now=start)
        with pytest.raises(QuotaError, match="20"):
            charge_quota(s, "a", "imports", now=start)
        charge_quota(s, "a", "count", now=start + timedelta(hours=24))
        s.commit()
        assert len(s.exec(select(ScanQuota).where(ScanQuota.client_ip_hash == "a")).all()) == 1


def test_ip_hash_depends_on_the_salt_and_hides_the_address(monkeypatch) -> None:
    monkeypatch.setenv("SCAN_IP_SALT", "one")
    first = hash_ip("203.0.113.9")
    assert first == hash_ip("203.0.113.9") and "203.0.113.9" not in first
    monkeypatch.setenv("SCAN_IP_SALT", "two")
    assert hash_ip("203.0.113.9") != first
    monkeypatch.setenv("SCAN_IP_SALT", "")  # no salt configured: a random one per process
    assert hash_ip("203.0.113.9") == hash_ip("203.0.113.9") != first
