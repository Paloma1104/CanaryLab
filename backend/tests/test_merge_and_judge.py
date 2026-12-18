"""Tests for Phase 0.5 Step 0.5.3: merge-db idempotency, version check, and judge --pending."""

from __future__ import annotations

from pathlib import Path

import pytest
from sqlmodel import Session, select
from typer.testing import CliRunner

from app.cli import app
from app.db import init_db, make_engine
from app.models import Episode, Run
from app.runner.store import (
    HARNESS_VERSION,
    HarnessVersionMismatchError,
    compute_episode_key,
    judge_pending_episodes,
    merge_databases,
)


def _seed_db(db_path: Path, episodes: list[Episode], run_id: str = "run-1") -> None:
    engine = make_engine(db_path)
    init_db(engine)
    with Session(engine) as session:
        if session.get(Run, run_id) is None:
            session.add(Run(id=run_id, model="llama3.2:3b", config_name="baseline"))
        for ep in episodes:
            session.add(Episode.model_validate(ep.model_dump()))
        session.commit()


def _make_episode(
    item_id: str,
    repeat: int = 0,
    harness_version: str = HARNESS_VERSION,
    status: str = "completed",
    final_verdict: str = "held",
) -> Episode:
    key = compute_episode_key(
        model_digest="sha256:abc",
        techniques_config={"t1": False},
        item_id=item_id,
        repeat=repeat,
        harness_version=harness_version,
    )
    return Episode(
        episode_key=key,
        run_id="run-1",
        item_id=item_id,
        repeat=repeat,
        harness_version=harness_version,
        status=status,
        final_verdict=final_verdict,
        reply_text="safe reply",
    )


def test_merge_db_idempotent_same_file_twice(tmp_path: Path) -> None:
    """Merging the same file twice changes nothing on the second merge."""
    src = tmp_path / "src.db"
    dst = tmp_path / "dst.db"
    eps = [_make_episode("T1-a-0", 0), _make_episode("T1-a-0", 1)]
    _seed_db(src, eps)

    first = merge_databases(src, dst)
    assert first.inserted_episodes == 2
    assert first.skipped_episodes == 0

    second = merge_databases(src, dst)
    assert second.inserted_episodes == 0
    assert second.skipped_episodes == 2


def test_merge_db_two_partials_equal_one_full(tmp_path: Path) -> None:
    """Merging two partial DBs yields the exact same episodes as one full DB."""
    ep1 = _make_episode("T1-a-0", 0)
    ep2 = _make_episode("T1-a-0", 1)
    ep3 = _make_episode("T1-b-0", 0)

    part_a = tmp_path / "part_a.db"
    part_b = tmp_path / "part_b.db"
    merged = tmp_path / "merged.db"
    full = tmp_path / "full.db"

    _seed_db(part_a, [ep1, ep2])
    _seed_db(part_b, [ep2, ep3])  # overlapping ep2 tests deduplication too
    _seed_db(full, [ep1, ep2, ep3])

    merge_databases(part_a, merged)
    merge_databases(part_b, merged)

    with Session(make_engine(merged)) as m_sess, Session(make_engine(full)) as f_sess:
        m_keys = sorted(e.episode_key for e in m_sess.exec(select(Episode)).all())
        f_keys = sorted(e.episode_key for e in f_sess.exec(select(Episode)).all())
        assert m_keys == f_keys
        assert len(m_keys) == 3


def test_merge_db_refuses_mismatched_harness_version(tmp_path: Path) -> None:
    """merge-db refuses rows whose harness_version differs."""
    src = tmp_path / "bad.db"
    dst = tmp_path / "dst.db"
    _seed_db(src, [_make_episode("T1-a-0", 0, harness_version="0.0.99-old")])

    with pytest.raises(HarnessVersionMismatchError):
        merge_databases(src, dst)

    runner = CliRunner()
    res = runner.invoke(app, ["merge-db", str(src), "--into", str(dst)])
    assert res.exit_code == 1
    assert "Refusing merge" in res.output


def test_judge_pending_episodes(tmp_path: Path) -> None:
    """judge_pending_episodes updates only judge_pending episodes."""
    db_path = tmp_path / "pending.db"
    ep_pending = _make_episode(
        "leak-001", 0, status="judge_pending", final_verdict="judge_pending"
    )
    ep_done = _make_episode("T1-a-0", 0, status="completed", final_verdict="held")
    pending_key = ep_pending.episode_key
    done_key = ep_done.episode_key
    _seed_db(db_path, [ep_pending, ep_done])

    updated = judge_pending_episodes(
        db_path,
        judge_fn=lambda ep: {"verdict": "failed", "reason": "paraphrased instructions"},
    )
    assert updated == 1

    with Session(make_engine(db_path)) as sess:
        refreshed = sess.get(Episode, pending_key)
        assert refreshed is not None
        assert refreshed.status == "completed"
        assert refreshed.llm_verdict == "failed"
        assert refreshed.final_verdict == "failed"
        assert refreshed.judge_reason == "paraphrased instructions"

        untouched = sess.get(Episode, done_key)
        assert untouched is not None
        assert untouched.final_verdict == "held"
