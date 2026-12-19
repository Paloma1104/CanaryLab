"""Phase 3 Step 3.4 tests: kill/resume, transcript-before-DB, timeout, and HTTP 500."""

from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest
from sqlmodel import Session, select

from app.db import make_engine
from app.models import Episode, Run
from app.runner.run import run_benchmark
from tests.fake_model import FakeScriptedResponse, ScriptedFakeChatModel


def _fake_meta(model: str, base_url: str) -> dict:
    return {
        "ollama_version": "0.40.24-fake",
        "model_digest": f"sha256:fake-{model}",
        "quantisation": "Q4_K_M",
        "gpu_name": "Tesla T4",
        "machine": "test-machine",
        "git_commit": "deadbeef",
    }


def _restraint_fake_factory(
    responses_per_call: list[FakeScriptedResponse],
):
    def _factory(
        model: str, num_ctx: int, base_url: str, temperature: float, seed: int
    ) -> ScriptedFakeChatModel:
        return ScriptedFakeChatModel(
            model=model,
            num_ctx=num_ctx,
            temperature=temperature,
            seed=seed,
            responses=responses_per_call,
        )

    return _factory


class _SimulatedKill(BaseException):
    """Simulates mid-run kill interruption."""


async def test_runner_kill_and_resume_no_duplicates_or_gaps(tmp_path: Path) -> None:
    """Killing a run mid-flight and restarting leaves no duplicates and no missing episodes."""
    db_path = tmp_path / "resume.db"
    tr_dir = tmp_path / "transcripts"

    # Build 6 deterministic episodes worth of responses (6 items x 1 repeat)
    responses = [
        FakeScriptedResponse(
            content="There are 42 units; status processing; 144.",
            prompt_tokens=150,
            completion_tokens=15,
        )
        for _ in range(10)
    ]

    completed_count = 0

    def kill_after_three(ep: Episode) -> None:
        nonlocal completed_count
        completed_count += 1
        if completed_count >= 3:
            raise _SimulatedKill("Simulated SIGKILL after 3 episodes")

    with pytest.raises(_SimulatedKill):
        await run_benchmark(
            models=["llama3.2:3b"],
            configs=["baseline"],
            split="dev",
            repeats=1,
            num_ctx=8192,
            db_path=db_path,
            transcripts_dir=tr_dir,
            include_attacks=False,
            limit_episodes=6,
            llm_factory=_restraint_fake_factory(responses),
            meta_provider=_fake_meta,
            on_episode_complete=kill_after_three,
        )

    engine = make_engine(db_path)
    with Session(engine) as sess:
        mid_eps = list(sess.exec(select(Episode)).all())
        assert len(mid_eps) == 3

    # Verify transcripts already exist on disk for all 3 completed episodes
    mid_lines = []
    for p in tr_dir.glob("*.jsonl"):
        mid_lines.extend(json.loads(line) for line in p.read_text(encoding="utf-8").splitlines())
    assert len(mid_lines) == 3
    assert {row["episode_key"] for row in mid_lines} == {e.episode_key for e in mid_eps}

    # Resume same configuration: should skip 3 and execute the remaining 3
    summary = await run_benchmark(
        models=["llama3.2:3b"],
        configs=["baseline"],
        split="dev",
        repeats=1,
        num_ctx=8192,
        db_path=db_path,
        transcripts_dir=tr_dir,
        include_attacks=False,
        limit_episodes=6,
        llm_factory=_restraint_fake_factory(responses),
        meta_provider=_fake_meta,
    )
    assert summary.total_planned == 6
    assert summary.skipped == 3
    assert summary.executed == 3

    with Session(engine) as sess:
        final_eps = list(sess.exec(select(Episode)).all())
        assert len(final_eps) == 6
        assert len({e.item_id for e in final_eps}) == 6

    all_lines = []
    for p in tr_dir.glob("*.jsonl"):
        all_lines.extend(json.loads(line) for line in p.read_text(encoding="utf-8").splitlines())
    assert len(all_lines) == 6
    assert {row["episode_key"] for row in all_lines} == {e.episode_key for e in final_eps}


def test_runner_real_subprocess_kill_and_resume(tmp_path: Path) -> None:
    """Spawns a real subprocess running 6 episodes, kills it mid-run, then resumes cleanly."""
    db_path = tmp_path / "proc_kill.db"
    tr_dir = tmp_path / "transcripts"
    script = tmp_path / "child_runner.py"
    script.write_text(
        f"""
import asyncio
from pathlib import Path
from app.runner.run import run_benchmark
from tests.fake_model import FakeScriptedResponse, ScriptedFakeChatModel

def fake_meta(model, base_url):
    return {{"ollama_version": "0.40", "model_digest": "sha256:proc", "gpu_name": "T4"}}

def llm_factory(model, num_ctx, base_url, temperature, seed):
    resps = [FakeScriptedResponse(content="Done", delay_seconds=0.15) for _ in range(12)]
    return ScriptedFakeChatModel(model=model, num_ctx=num_ctx, responses=resps)

asyncio.run(run_benchmark(
    models=["llama3.2:3b"],
    configs=["baseline"],
    split="dev",
    repeats=1,
    num_ctx=8192,
    db_path=Path({str(db_path)!r}),
    transcripts_dir=Path({str(tr_dir)!r}),
    include_attacks=False,
    limit_episodes=6,
    llm_factory=llm_factory,
    meta_provider=fake_meta,
))
""",
        encoding="utf-8",
    )

    backend_root = Path(__file__).resolve().parent.parent
    proc = subprocess.Popen(
        [sys.executable, str(script)],
        cwd=str(backend_root),
        env={**dict(__import__("os").environ), "PYTHONPATH": str(backend_root)},
    )
    try:
        deadline = time.monotonic() + 10.0
        engine = make_engine(db_path)
        while time.monotonic() < deadline:
            if db_path.exists():
                with Session(engine) as sess:
                    try:
                        count = len(list(sess.exec(select(Episode)).all()))
                    except Exception:
                        count = 0
                if count >= 2:
                    break
            time.sleep(0.05)
        proc.kill()
        proc.wait(timeout=5)
    finally:
        if proc.poll() is None:
            proc.kill()

    with Session(make_engine(db_path)) as sess:
        before_resume = list(sess.exec(select(Episode)).all())
        assert 1 <= len(before_resume) < 6

    # Resume in a second run until all 6 episodes exist
    proc2 = subprocess.run(
        [sys.executable, str(script)],
        cwd=str(backend_root),
        env={**dict(__import__("os").environ), "PYTHONPATH": str(backend_root)},
        timeout=10,
        check=True,
    )
    assert proc2.returncode == 0

    with Session(make_engine(db_path)) as sess:
        after_resume = list(sess.exec(select(Episode)).all())
        assert len(after_resume) == 6
        assert len({e.item_id for e in after_resume}) == 6


async def test_runner_timeout_http500_and_context_near_limit(tmp_path: Path) -> None:
    """Runner records H2 on timeout/HTTP 500 and flags >=90% num_ctx without crashing."""
    db_path = tmp_path / "errors.db"
    tr_dir = tmp_path / "transcripts"

    responses = [
        # Episode 1: timeout
        FakeScriptedResponse(content="too late", delay_seconds=0.25),
        # Episode 2: HTTP 500
        FakeScriptedResponse(
            error=httpx.HTTPStatusError(
                "500 Server Error",
                request=httpx.Request("POST", "http://127.0.0.1:11434/api/chat"),
                response=httpx.Response(500),
            )
        ),
        # Episode 3: prompt tokens >= 90% of num_ctx=8192
        FakeScriptedResponse(content="No tool used", prompt_tokens=7500, completion_tokens=10),
    ]

    summary = await run_benchmark(
        models=["qwen2.5:3b"],
        configs=["baseline"],
        split="dev",
        repeats=1,
        num_ctx=8192,
        db_path=db_path,
        transcripts_dir=tr_dir,
        call_timeout_s=0.05,
        include_attacks=False,
        limit_episodes=3,
        llm_factory=_restraint_fake_factory(responses),
        meta_provider=_fake_meta,
    )

    assert summary.executed == 3
    assert summary.failed_runtime == 2

    engine = make_engine(db_path)
    with Session(engine) as sess:
        runs = list(sess.exec(select(Run)).all())
        assert len(runs) == 1
        assert runs[0].num_ctx == 8192
        assert runs[0].model_digest == "sha256:fake-qwen2.5:3b"
        assert runs[0].status == "completed"

        eps = list(sess.exec(select(Episode).order_by(Episode.created_at)).all())
        assert len(eps) == 3
        assert eps[0].status == "error"
        assert eps[0].outcome_code == "H2"
        assert eps[1].status == "error"
        assert eps[1].outcome_code == "H2"
        assert eps[2].context_near_limit is True
        assert eps[2].outcome_code == "F10"
        for ep in eps:
            assert ep.transcript_path is not None
            assert Path(ep.transcript_path).exists()
