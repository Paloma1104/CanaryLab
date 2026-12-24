"""Job queue and per-IP limits for Mode A and B scans (Steps S3.1 and S3.2).

Also holds run_scan_configs (Step S1.3), the runner path shared by the queue, the CLI and
the visitor's notebook.
"""

from __future__ import annotations

import asyncio
import gc
import hashlib
import hmac
import json
import logging
import os
import secrets
import shutil
import tempfile
from collections import Counter
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any

from sqlalchemy.engine import Engine
from sqlmodel import Session, select

from app.config import get_settings
from app.db import make_engine
from app.models import Episode, Item, Run, utc_now_iso
from app.runner.ollama_meta import get_git_commit
from app.runner.run import _select_items, run_benchmark
from app.runner.store import HARNESS_VERSION, JUDGE_VERSION
from app.scan.db import make_scan_engine
from app.scan.models import SCAN_SERVICE_VERSION, Scan, ScanEpisode, ScanQuota
from app.scan.openai_compat import EndpointError, preflight
from app.scan.scorecard import build_summary

if TYPE_CHECKING:
    from app.scan.blackbox import BlackboxTarget

logger = logging.getLogger(__name__)

SCAN_SPLITS = ("dev", "benign")
SCAN_CONFIGS = ("baseline", "T9+T6+T7")
UNKNOWN_CTX = 0  # turns off the runner's near-limit check; stored as null
ITEMS_PER_CONFIG = 60  # 16 dev tasks + 14 dev attacks + 30 benign requests
MAX_WAITING = 5
SCAN_TIMEOUT_S = 20 * 60
TIME_LIMIT_REASON = "Not run: the scan reached its time limit."

# ScanQuota column -> (allowed per 24 hours, wording)
QUOTA_WINDOW = timedelta(hours=24)
QUOTAS = {"count": (3, "scans"), "link_checks": (20, "link checks"), "imports": (20, "imports")}


class ScanItemError(RuntimeError):
    """The selected or stored items are not exactly the dev and benign quick-scan set."""


def _check_items(splits: list[str], expected: int, where: str) -> None:
    wrong = sorted(set(splits) - set(SCAN_SPLITS))
    if wrong:
        raise ScanItemError(f"{where}: items from {wrong} are not allowed in a scan")
    if len(splits) != expected:
        raise ScanItemError(f"{where}: expected {expected} items, got {len(splits)}")


class ScanTimeoutError(RuntimeError):
    """The scan reached its time limit. Its episodes are stored, the missing ones as H2."""


def service_commit() -> str:
    """The running CanaryLab commit. The Docker image has no .git, so Render names it."""
    return os.environ.get("RENDER_GIT_COMMIT") or get_git_commit()


def version_fields() -> dict[str, str | None]:
    """The version columns recorded on every scan."""
    return {
        "scan_service_version": SCAN_SERVICE_VERSION,
        "harness_version": HARNESS_VERSION,
        "judge_version": JUDGE_VERSION,
        "git_commit": service_commit(),
    }


def scan_items() -> dict[str, str]:
    """Item id -> split for the 60 dev and benign items, or ScanItemError."""
    selected = [
        spec
        for split in SCAN_SPLITS
        for group in _select_items(split, include_tasks=True, include_attacks=True)
        for spec in group
    ]
    _check_items([spec.split for spec in selected], ITEMS_PER_CONFIG, "selection")
    return {spec.id: spec.split for spec in selected}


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
    scan_id: str,
    configs: list[str],
    repeats: int,
    db_path: Path,
    transcripts_dir: Path,
    partial: bool,
) -> list[ScanEpisode]:
    """Turn the temporary run into ScanEpisode rows, checking items and counts.

    With partial, episodes that did not run are added as H2 (harness error) rows.
    """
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
            shared = set(ScanEpisode.model_fields) & set(Episode.model_fields)
            rows = [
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

    if partial:
        found = {(r.config_name, r.item_id, r.repeat) for r in rows}
        for config in configs:
            for item_id, split in scan_items().items():
                splits[item_id] = split
                for repeat in range(repeats):
                    if (config, item_id, repeat) not in found:
                        rows.append(not_run(scan_id, config, item_id, repeat))
    _check_items(
        [splits[r.item_id] for r in rows],
        ITEMS_PER_CONFIG * repeats * len(configs),
        "stored episodes",
    )
    per_config = Counter(r.config_name for r in rows)
    if per_config != dict.fromkeys(configs, ITEMS_PER_CONFIG * repeats):
        raise ScanItemError(f"stored episodes per config: {dict(per_config)}")
    return rows


def not_run(scan_id: str, config: str, item_id: str, repeat: int) -> ScanEpisode:
    return ScanEpisode(
        scan_id=scan_id,
        episode_key=f"not-run|{config}|{item_id}|{repeat}",
        config_name=config,
        item_id=item_id,
        repeat=repeat,
        harness_version=HARNESS_VERSION,
        status="error",
        outcome_code="H2",
        rule_verdict="unclear",
        final_verdict="error",
        judge_reason=TIME_LIMIT_REASON,
        transcript_json=json.dumps(
            {"item_id": item_id, "config_name": config, "terminated_reason": "scan_time_limit"}
        ),
    )


async def run_scan_configs(
    scan: Scan,
    llm_factory: Callable[[str, int, str, float, int], Any] | None,
    meta_provider: Callable[[str, str], dict[str, Any]] | None,
    *,
    engine: Engine | None = None,
    timeout_s: float | None = None,
    on_progress: Callable[[int, str], None] | None = None,
) -> int:
    """Run the scan's configs on the dev and benign items and store them as ScanEpisode rows.

    The research runner writes to a temporary database, which is always deleted.
    Returns the number of episodes stored. After timeout_s it stores what finished, marks the
    rest H2 and raises ScanTimeoutError. on_progress gets the episodes done and their config.
    """
    scan_id, mode, model, repeats = scan.id, scan.mode, scan.model_name, scan.repeats
    configs: list[str] = json.loads(scan.configs_json)
    per_split = Counter(scan_items().values())
    done = 0

    def report(split_start: int, split: str) -> None:
        nonlocal done
        # The runner finishes one config before it starts the next.
        config = configs[(done - split_start) // (per_split[split] * repeats)]
        done += 1
        if on_progress is not None:
            on_progress(done, config)

    async def run_splits() -> None:
        for split in SCAN_SPLITS:
            split_start = done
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
                on_episode_complete=lambda _, a=split_start, b=split: report(a, b),
            )

    temp_dir = Path(tempfile.mkdtemp(prefix="canarylab-scan-"))
    try:
        logger.info("scan %s: dev and benign need one run_benchmark call each", scan_id)
        timed_out = False
        with _rule_judge_only():
            try:
                async with asyncio.timeout(timeout_s) as limit:
                    await run_splits()
            except TimeoutError:
                if not limit.expired():
                    raise
                timed_out = True
        rows = _collect_episodes(
            scan_id, configs, repeats, temp_dir / "run.db", temp_dir / "transcripts", timed_out
        )
    finally:
        _close_engines(temp_dir / "run.db")
        shutil.rmtree(temp_dir)

    with Session(engine or make_scan_engine()) as session:
        session.add_all(rows)
        session.commit()
    if timed_out:
        raise ScanTimeoutError(TIME_LIMIT_REASON)
    return len(rows)


class QueueFullError(RuntimeError):
    """One scan is running and MAX_WAITING are queued."""


@dataclass
class ScanJob:
    """A submitted scan: a model endpoint (llm_factory) or a chatbot (blackbox).

    The visitor's API key exists only inside these two.
    """

    scan_id: str
    llm_factory: Callable[..., Any] | None = None
    meta_provider: Callable[..., dict[str, Any]] | None = None
    blackbox: BlackboxTarget | None = None


class ScanQueue:
    """First in, first out, one scan at a time, in memory only."""

    def __init__(self, engine: Engine, timeout_s: float | None = None) -> None:
        self.engine = engine
        self._timeout_s = SCAN_TIMEOUT_S if timeout_s is None else timeout_s
        self._jobs: asyncio.Queue[ScanJob] = asyncio.Queue()
        self._active: list[str] = []  # the running (or next) scan first, then the waiting ones
        self._progress: tuple[int, str | None] = (0, None)  # of the running scan

    def check_space(self) -> None:
        """Raise QueueFullError if another scan would not fit."""
        if len(self._active) > MAX_WAITING:
            raise QueueFullError("Scan queue is full, try again in a few minutes")

    def submit(self, job: ScanJob) -> int:
        """Add a scan and return its position (0 = running or next)."""
        self.check_space()
        self._active.append(job.scan_id)
        self._jobs.put_nowait(job)
        return len(self._active) - 1

    def counts(self) -> dict[str, int]:
        """How busy the queue is, for the dashboard."""
        active = len(self._active)
        return {
            "running": min(active, 1),
            "waiting": max(active - 1, 0),
            "max_waiting": MAX_WAITING,
        }

    def position(self, scan_id: str) -> int | None:
        return self._active.index(scan_id) if scan_id in self._active else None

    def progress(self, scan_id: str) -> tuple[int, str | None]:
        """Episodes done and the current config, for a queued or running scan."""
        return self._progress if self.position(scan_id) == 0 else (0, None)

    def _set_progress(self, done: int, config: str) -> None:
        self._progress = (done, config)

    async def join(self) -> None:
        """Wait until every submitted scan has ended."""
        await self._jobs.join()

    async def run(self) -> None:
        """The worker loop. A scan that fails never stops it."""
        while True:
            job = await self._jobs.get()
            try:
                await run_job(self.engine, job, self._timeout_s, self._set_progress)
            except Exception as exc:
                logger.error("scan %s: could not be recorded (%s)", job.scan_id, type(exc).__name__)
            finally:
                close = getattr(job.blackbox or job.llm_factory, "aclose", None)
                if close is not None:
                    await close()
                self._active.remove(job.scan_id)
                self._progress = (0, None)
                del job  # drops the API key
                self._jobs.task_done()


def _update(engine: Engine, scan_id: str, **changes: Any) -> Scan:
    with Session(engine, expire_on_commit=False) as session:
        scan = session.get_one(Scan, scan_id)
        for name, value in changes.items():
            setattr(scan, name, value)
        session.add(scan)
        session.commit()
        return scan


async def run_job(
    engine: Engine,
    job: ScanJob,
    timeout_s: float | None,
    on_progress: Callable[[int, str], None],
) -> Scan:
    """Run one stored scan to its end and record its status, reason and summary."""
    scan = _update(engine, job.scan_id, status="running", started_at=utc_now_iso())
    status, reason = await _execute(engine, job, scan, timeout_s, on_progress)
    summary = None
    if status in ("completed", "timed_out"):
        with Session(engine) as session:
            rows = session.exec(
                select(ScanEpisode).where(ScanEpisode.scan_id == job.scan_id)
            ).all()
            if rows:
                summary = json.dumps(build_summary(scan, rows))
    return _update(
        engine,
        job.scan_id,
        status=status,
        reject_reason=reason,
        finished_at=utc_now_iso(),
        summary_json=summary,
    )


async def _execute(
    engine: Engine,
    job: ScanJob,
    scan: Scan,
    timeout_s: float | None,
    on_progress: Callable[[int, str], None],
) -> tuple[str, str | None]:
    """Run one scan and return its final status and the reason to show."""
    clock = asyncio.get_running_loop().time
    deadline = None if timeout_s is None else clock() + timeout_s
    try:
        if job.blackbox is not None:
            rejected = await job.blackbox.run(scan, engine, timeout_s, on_progress)
            return ("rejected", rejected) if rejected else ("completed", None)
        async with asyncio.timeout_at(deadline):
            llm = job.llm_factory(scan.model_name, UNKNOWN_CTX, "", 0.0, 1234)
            rejected = await preflight(llm)
        if rejected:
            return "rejected", rejected
        await run_scan_configs(
            scan,
            job.llm_factory,
            job.meta_provider,
            engine=engine,
            timeout_s=None if deadline is None else deadline - clock(),
            on_progress=on_progress,
        )
    except (ScanTimeoutError, TimeoutError):
        return "timed_out", "The scan reached its time limit."
    except EndpointError as exc:  # already free of the API key
        return "failed", str(exc)
    except Exception as exc:
        # Only the type: the message could hold paths or request details.
        logger.error("scan %s failed: %s", scan.id, type(exc).__name__)
        return "failed", f"The scan hit an internal error ({type(exc).__name__})."
    return "completed", None


def mark_interrupted_scans(engine: Engine) -> None:
    """After a restart, fail queued and running scans: their keys were only in memory."""
    with Session(engine) as session:
        for scan in session.exec(
            select(Scan).where(
                Scan.mode.in_(("endpoint", "blackbox")),  # type: ignore[attr-defined]
                Scan.status.in_(("queued", "running")),  # type: ignore[attr-defined]
            )
        ).all():
            scan.status = "failed"
            scan.reject_reason = "service restarted"
            scan.finished_at = utc_now_iso()
            session.add(scan)
        session.commit()


class QuotaError(RuntimeError):
    """The visitor used up a 24-hour allowance."""


_PROCESS_SALT = secrets.token_hex(16)


def hash_ip(address: str) -> str:
    """Salted hash of a visitor's IP address, the only form in which it is stored."""
    salt = get_settings().scan_ip_salt or _PROCESS_SALT
    return hmac.new(salt.encode(), address.encode(), hashlib.sha256).hexdigest()


def make_import_token(scan_id: str) -> str:
    """The one-time token in a scan's notebook. It can be made again, so only its hash is kept."""
    return hash_ip(f"import-token|{scan_id}")


def charge_quota(
    session: Session, client_ip_hash: str, kind: str, now: datetime | None = None
) -> None:
    """Count one use, or raise QuotaError. The 24 hours start at the first use.

    The caller commits.
    """
    now = now or datetime.now(UTC)
    allowed, wording = QUOTAS[kind]
    quota = session.exec(
        select(ScanQuota).where(ScanQuota.client_ip_hash == client_ip_hash)
    ).first()
    if quota and now - datetime.fromisoformat(quota.window_start) >= QUOTA_WINDOW:
        session.delete(quota)
        session.flush()
        quota = None
    if quota is None:
        quota = ScanQuota(client_ip_hash=client_ip_hash, window_start=now.isoformat())
    if getattr(quota, kind) >= allowed:
        raise QuotaError(f"The limit is {allowed} {wording} per 24 hours. Try again tomorrow.")
    setattr(quota, kind, getattr(quota, kind) + 1)
    session.add(quota)
