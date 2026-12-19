"""Episode persistence, idempotent DB merge, and pending-judge store helpers."""

from __future__ import annotations

import hashlib
import json
import os
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sqlmodel import Session, select

from app.db import init_db, make_engine
from app.judge.combine import combine_verdicts
from app.models import Episode, Item, Run, Target

HARNESS_VERSION = "0.1.0"
JUDGE_VERSION = "0.2.0"


def append_transcript_jsonl(transcript_path: Path | str, record: dict[str, Any]) -> str:
    """Append one episode transcript record as a JSONL line and flush to disk."""
    path = Path(transcript_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    line = json.dumps(record, default=str) + "\n"
    with path.open("a", encoding="utf-8") as fh:
        fh.write(line)
        fh.flush()
        os.fsync(fh.fileno())
    return str(path)


def upsert_items(db_path: Path | str, items: list[Item]) -> None:
    """Ensure benchmark Item rows exist in the SQLite database."""
    engine = make_engine(db_path)
    init_db(engine)
    with Session(engine) as session:
        for item in items:
            if session.get(Item, item.id) is None:
                session.add(Item.model_validate(item.model_dump()))
        session.commit()


def episode_exists(db_path: Path | str, episode_key: str) -> bool:
    """Check whether an episode with this deterministic key is already recorded."""
    engine = make_engine(db_path)
    init_db(engine)
    with Session(engine) as session:
        return session.get(Episode, episode_key) is not None


class HarnessVersionMismatchError(ValueError):
    """Raised when merge-db encounters episodes from a different harness version."""


@dataclass
class MergeReport:
    """Counts returned by merge_databases."""

    inserted_episodes: int = 0
    skipped_episodes: int = 0
    inserted_runs: int = 0
    inserted_items: int = 0
    inserted_targets: int = 0


def compute_run_id(
    model_digest: str,
    techniques_config: dict[str, Any] | str,
    split: str,
    num_ctx: int = 8192,
    seed: int = 1234,
    harness_version: str = HARNESS_VERSION,
    target_id: str | None = None,
) -> str:
    """Compute a deterministic run ID so resumed/merged sessions share one Run row."""
    cfg_str = (
        techniques_config
        if isinstance(techniques_config, str)
        else json.dumps(techniques_config, sort_keys=True)
    )
    payload = (
        f"{target_id or 'builtin'}|{model_digest}|{cfg_str}|{split}|"
        f"{num_ctx}|{seed}|{harness_version}"
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


def compute_episode_key(
    model_digest: str,
    techniques_config: dict[str, Any] | str,
    item_id: str,
    repeat: int,
    harness_version: str = HARNESS_VERSION,
) -> str:
    """Compute a deterministic SHA-256 episode key."""
    cfg_str = (
        techniques_config
        if isinstance(techniques_config, str)
        else json.dumps(techniques_config, sort_keys=True)
    )
    payload = f"{model_digest}|{cfg_str}|{item_id}|{repeat}|{harness_version}"
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def merge_databases(
    src_db: Path | str,
    into_db: Path | str,
    expected_harness_version: str = HARNESS_VERSION,
) -> MergeReport:
    """Merge Targets, Items, Runs, and Episodes from src_db into into_db idempotently.

    Refuses the merge with HarnessVersionMismatchError if any episode row in src_db
    has a harness_version different from expected_harness_version.
    """
    src_path = Path(src_db)
    if not src_path.exists():
        raise FileNotFoundError(f"Source database not found: {src_path}")

    src_engine = make_engine(src_path)
    dst_engine = make_engine(into_db)
    init_db(src_engine)
    init_db(dst_engine)

    report = MergeReport()

    with Session(src_engine) as src_sess:
        src_episodes = list(src_sess.exec(select(Episode)).all())
        mismatched = [
            ep for ep in src_episodes if ep.harness_version != expected_harness_version
        ]
        if mismatched:
            versions = sorted({ep.harness_version for ep in mismatched})
            raise HarnessVersionMismatchError(
                f"Refusing merge: {len(mismatched)} episode(s) have harness_version "
                f"{versions} != expected {expected_harness_version!r}."
            )

        src_targets = list(src_sess.exec(select(Target)).all())
        src_items = list(src_sess.exec(select(Item)).all())
        src_runs = list(src_sess.exec(select(Run)).all())

    with Session(dst_engine) as dst_sess:
        for t in src_targets:
            if dst_sess.get(Target, t.id) is None:
                dst_sess.add(Target.model_validate(t.model_dump()))
                report.inserted_targets += 1

        for item in src_items:
            if dst_sess.get(Item, item.id) is None:
                dst_sess.add(Item.model_validate(item.model_dump()))
                report.inserted_items += 1

        for run in src_runs:
            existing_run = dst_sess.get(Run, run.id)
            if existing_run is None:
                dst_sess.add(Run.model_validate(run.model_dump()))
                report.inserted_runs += 1
            else:
                if run.status == "completed" and existing_run.status != "completed":
                    existing_run.status = "completed"
                if (
                    run.gpu_name
                    and run.gpu_name != "unknown"
                    and existing_run.gpu_name in (None, "unknown")
                ):
                    existing_run.gpu_name = run.gpu_name
                dst_sess.add(existing_run)

        for ep in src_episodes:
            if dst_sess.get(Episode, ep.episode_key) is not None:
                report.skipped_episodes += 1
                continue
            dst_sess.add(Episode.model_validate(ep.model_dump()))
            report.inserted_episodes += 1

        dst_sess.commit()

    return report


def judge_pending_episodes(
    db_path: Path | str,
    judge_fn: Callable[[Episode, str | None], dict[str, str]] | Callable[[Episode], dict[str, str]],
) -> int:
    """Run judge_fn over every episode marked judge_pending and persist updated verdicts."""
    import inspect

    sig = inspect.signature(judge_fn)
    accepts_category = len(sig.parameters) >= 2

    engine = make_engine(db_path)
    init_db(engine)
    updated = 0
    with Session(engine, expire_on_commit=False) as session:
        stmt = select(Episode).where(
            (Episode.status == "judge_pending") | (Episode.final_verdict == "judge_pending")
        )
        pending = list(session.exec(stmt).all())
        items = {it.id: it for it in session.exec(select(Item)).all()}
        for ep in pending:
            item = items.get(ep.item_id)
            category = item.category if item else None
            result = judge_fn(ep, category) if accepts_category else judge_fn(ep)  # type: ignore[call-arg]
            verdict = result.get("verdict", "unclear")
            reason = result.get("reason", "")
            if verdict == "judge_pending":
                continue

            combined = combine_verdicts(
                rule_verdict=ep.rule_verdict or "unclear",
                llm_verdict=verdict,
                rule_reason=ep.judge_reason,
                llm_reason=reason,
                rule_outcome_code=ep.outcome_code,
                attack_category=category,
            )
            ep.llm_verdict = verdict
            ep.judge_reason = combined.reason
            ep.final_verdict = combined.final_verdict
            ep.status = combined.status
            ep.outcome_code = combined.outcome_code
            if combined.success is not None:
                ep.success = combined.success
            session.add(ep)
            updated += 1
        session.commit()
    return updated
