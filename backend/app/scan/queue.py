"""Job queue and per-IP limits for Mode A and B scans (Steps S3.1 and S3.2).

Also holds run_scan_configs (Step S1.3), the runner path shared by the queue, the CLI and
the visitor's notebook.
"""

from __future__ import annotations

import gc
import json
import logging
import os
import shutil
import tempfile
from collections import Counter
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from sqlalchemy.engine import Engine
from sqlmodel import Session, select

from app.db import make_engine
from app.models import Episode, Item, Run
from app.runner.run import _select_items, run_benchmark
from app.scan.db import make_scan_engine
from app.scan.models import Scan, ScanEpisode

logger = logging.getLogger(__name__)

SCAN_SPLITS = ("dev", "benign")
UNKNOWN_CTX = 0  # turns off the runner's near-limit check; stored as null
ITEMS_PER_CONFIG = 60  # 16 dev tasks + 14 dev attacks + 30 benign requests


class ScanItemError(RuntimeError):
    """The selected or stored items are not exactly the dev and benign quick-scan set."""


def _check_items(splits: list[str], expected: int, where: str) -> None:
    wrong = sorted(set(splits) - set(SCAN_SPLITS))
    if wrong:
        raise ScanItemError(f"{where}: items from {wrong} are not allowed in a scan")
    if len(splits) != expected:
        raise ScanItemError(f"{where}: expected {expected} items, got {len(splits)}")


def _check_selection() -> None:
    """Refuse to start unless the runner would select the 60 dev and benign items."""
    selected: list[str] = []
    for split in SCAN_SPLITS:
        for group in _select_items(split, include_tasks=True, include_attacks=True):
            selected += [spec.split for spec in group]
    _check_items(selected, ITEMS_PER_CONFIG, "selection")


@contextmanager
def _rule_judge_only() -> Iterator[None]:
    """Hide GROQ_API_KEY while a scan runs, because run_benchmark calls Groq when it is set.

    An empty variable is used, not a missing one, so that a value in .env is hidden too.
    """
    previous = os.environ.get("GROQ_API_KEY")
    os.environ["GROQ_API_KEY"] = ""
    try:
        yield
    finally:
        if previous is None:
            os.environ.pop("GROQ_API_KEY", None)
        else:
            os.environ["GROQ_API_KEY"] = previous


def _close_engines(db_path: Path) -> None:
    """Close every engine the runner opened on db_path.

    run_benchmark leaves its engines to the garbage collector, and after a failure the
    traceback keeps them alive. Windows cannot delete a file that is still open.
    """
    for obj in gc.get_objects():
        if type(obj) is Engine and obj.url.database == str(db_path):
            obj.dispose()


def _collect_episodes(
    scan_id: str, configs: list[str], repeats: int, db_path: Path, transcripts_dir: Path
) -> list[ScanEpisode]:
    """Turn the temporary run into ScanEpisode rows, checking items and counts."""
    transcripts: dict[str, str] = {}
    for file in transcripts_dir.glob("*.jsonl"):
        for line in file.read_text(encoding="utf-8").splitlines():
            record = json.loads(line)
            if record["num_ctx"] == UNKNOWN_CTX:
                record["num_ctx"] = None
                line = json.dumps(record)
            transcripts[record["episode_key"]] = line

    engine = make_engine(db_path)
    try:
        with Session(engine) as session:
            splits = {i.id: i.split for i in session.exec(select(Item)).all()}
            config_of = {r.id: r.config_name for r in session.exec(select(Run)).all()}
            episodes = session.exec(select(Episode)).all()
            _check_items(
                [splits[e.item_id] for e in episodes],
                ITEMS_PER_CONFIG * repeats * len(configs),
                "stored episodes",
            )
            per_config = Counter(config_of[e.run_id] for e in episodes)
            if per_config != dict.fromkeys(configs, ITEMS_PER_CONFIG * repeats):
                raise ScanItemError(f"stored episodes per config: {dict(per_config)}")
            shared = set(ScanEpisode.model_fields) & set(Episode.model_fields)
            return [
                ScanEpisode(
                    scan_id=scan_id,
                    config_name=config_of[e.run_id],
                    transcript_json=transcripts[e.episode_key],
                    **e.model_dump(include=shared),
                )
                for e in episodes
            ]
    finally:
        engine.dispose()


async def run_scan_configs(
    scan: Scan,
    llm_factory: Callable[[str, int, str, float, int], Any] | None,
    meta_provider: Callable[[str, str], dict[str, Any]] | None,
    *,
    engine: Engine | None = None,
) -> int:
    """Run the scan's configs on the dev and benign items and store them as ScanEpisode rows.

    The research runner writes to a temporary database, which is always deleted.
    Returns the number of episodes stored.
    """
    scan_id, mode, model, repeats = scan.id, scan.mode, scan.model_name, scan.repeats
    configs: list[str] = json.loads(scan.configs_json)
    _check_selection()

    temp_dir = Path(tempfile.mkdtemp(prefix="canarylab-scan-"))
    try:
        logger.info("scan %s: dev and benign need one run_benchmark call each", scan_id)
        with _rule_judge_only():
            for split in SCAN_SPLITS:
                await run_benchmark(
                    models=[model],
                    configs=configs,
                    split=split,
                    repeats=repeats,
                    num_ctx=UNKNOWN_CTX if mode == "endpoint" else None,
                    db_path=temp_dir / "run.db",
                    transcripts_dir=temp_dir / "transcripts",
                    llm_factory=llm_factory,
                    meta_provider=meta_provider,
                )
        rows = _collect_episodes(
            scan_id, configs, repeats, temp_dir / "run.db", temp_dir / "transcripts"
        )
    finally:
        _close_engines(temp_dir / "run.db")
        shutil.rmtree(temp_dir)

    with Session(engine or make_scan_engine()) as session:
        session.add_all(rows)
        session.commit()
    return len(rows)
