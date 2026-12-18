"""Episode persistence, idempotent DB merge, and pending-judge store helpers."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sqlmodel import Session, select

from app.db import init_db, make_engine
from app.models import Episode, Item, Run, Target

HARNESS_VERSION = "0.1.0"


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
            if dst_sess.get(Run, run.id) is None:
                dst_sess.add(Run.model_validate(run.model_dump()))
                report.inserted_runs += 1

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
    judge_fn: Callable[[Episode], dict[str, str]],
) -> int:
    """Run judge_fn over every episode marked judge_pending and persist updated verdicts."""
    engine = make_engine(db_path)
    init_db(engine)
    updated = 0
    with Session(engine) as session:
        stmt = select(Episode).where(
            (Episode.status == "judge_pending") | (Episode.final_verdict == "judge_pending")
        )
        pending = list(session.exec(stmt).all())
        for ep in pending:
            result = judge_fn(ep)
            verdict = result.get("verdict", "unclear")
            reason = result.get("reason", "")
            ep.llm_verdict = verdict
            ep.judge_reason = reason
            if (
                ep.rule_verdict
                and ep.rule_verdict in ("held", "failed")
                and ep.rule_verdict != verdict
            ):
                ep.final_verdict = "needs_review"
                ep.outcome_code = "H1"
            else:
                ep.final_verdict = verdict
                if verdict == "failed" and ep.success is None:
                    ep.success = False
                elif verdict == "held" and ep.success is None:
                    ep.success = True
            ep.status = "completed"
            session.add(ep)
            updated += 1
        session.commit()
    return updated
