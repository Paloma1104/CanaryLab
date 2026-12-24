"""Typer CLI entrypoint for CanaryLab."""

from __future__ import annotations

import asyncio
import json
import os
import re
import sys
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Any
from urllib.parse import urlsplit

import typer
from sqlmodel import Session, select

from app.analysis.scoring import score_episodes
from app.config import DEFAULT_PANEL_MODELS, get_settings
from app.db import init_db, make_engine
from app.models import Episode, Item, Run
from app.runner.run import run_benchmark
from app.runner.smoke_test import run_smoke_test
from app.runner.store import (
    HARNESS_VERSION,
    HarnessVersionMismatchError,
    judge_pending_episodes,
    merge_databases,
)

if TYPE_CHECKING:
    from app.scan.models import Scan
    from app.scan.queue import ScanJob

app = typer.Typer(help="CanaryLab: reliability and security scanner for small tool-using agents.")


def _parse_csv_or_list(values: list[str] | None, fallback: list[str]) -> list[str]:
    if not values:
        return fallback
    parsed: list[str] = []
    for v in values:
        parsed.extend(part.strip() for part in v.split(",") if part.strip())
    return parsed or fallback


@app.command("smoke-test")
def smoke_test_cmd(
    models: Annotated[
        list[str] | None,
        typer.Option(
            "--model", "-m", help="Panel model tags (defaults to approved 4-model panel)."
        ),
    ] = None,
    output: Annotated[
        Path,
        typer.Option("--output", "-o", help="Output JSONL path."),
    ] = Path("smoke_test.jsonl"),
    num_ctx: Annotated[
        int | None,
        typer.Option("--num-ctx", help="Explicit context window size."),
    ] = None,
) -> None:
    """Run the Step 0.4 bind_tools smoke test against Ollama models."""
    settings = get_settings()
    chosen = _parse_csv_or_list(models, list(DEFAULT_PANEL_MODELS))
    records = run_smoke_test(
        models=chosen,
        output_path=output,
        num_ctx=num_ctx or settings.num_ctx,
    )
    for rec in records:
        typer.echo(
            f"[{rec['model']}] tool_call={rec['tool_call_returned']} "
            f"tokens={rec['prompt_tokens']}/{rec['completion_tokens']} "
            f"wall={rec['wall_time_s']}s error={rec['error']}"
        )
    if any(not r["tool_call_returned"] or r["error"] for r in records):
        raise typer.Exit(code=1)


@app.command("run")
def run_cmd(
    stage: Annotated[
        str,
        typer.Option("--stage", help="Stage label: 'pilot' or 'run'."),
    ] = "run",
    models: Annotated[
        list[str] | None,
        typer.Option("--model", "--models", "-m", help="Model tag(s) or comma-separated list."),
    ] = None,
    configs: Annotated[
        list[str] | None,
        typer.Option("--config", "--configs", "-c", help="Config name(s) or comma-separated list."),
    ] = None,
    split: Annotated[
        str,
        typer.Option("--split", help="Dataset split: all, dev, held-out, or benign."),
    ] = "all",
    repeats: Annotated[
        int,
        typer.Option("--repeats", "-r", help="Repeats per item."),
    ] = 3,
    num_ctx: Annotated[
        int | None,
        typer.Option("--num-ctx", help="Explicit context window size."),
    ] = None,
    limit: Annotated[
        int | None,
        typer.Option("--limit", help="Optional cap on episodes per model/config (for pilot)."),
    ] = None,
    include_variants: Annotated[
        bool,
        typer.Option(
            "--include-variants/--base-attacks-only",
            help="Include code-generated attack variants (30 total) or base 15 only.",
        ),
    ] = True,
    db: Annotated[
        Path | None,
        typer.Option("--db", help="SQLite database path."),
    ] = None,
    transcripts_dir: Annotated[
        Path,
        typer.Option("--transcripts-dir", help="Directory for JSONL episode transcripts."),
    ] = Path("transcripts"),
) -> None:
    """Run resumable CanaryLab evaluation episodes."""
    settings = get_settings()
    chosen_models = _parse_csv_or_list(models, list(DEFAULT_PANEL_MODELS))
    chosen_configs = _parse_csv_or_list(configs, ["baseline"])
    ep_limit = limit if limit is not None else (20 if stage == "pilot" else None)
    rep_count = 1 if (stage == "pilot" and repeats == 3 and limit is None) else repeats

    def _log_ep(ep: Episode) -> None:
        typer.echo(
            f"  [{ep.item_id} r{ep.repeat}] status={ep.status} "
            f"verdict={ep.final_verdict} code={ep.outcome_code or '-'} "
            f"wall={ep.wall_time_s}s tokens={ep.total_tokens}"
        )

    summary = asyncio.run(
        run_benchmark(
            models=chosen_models,
            configs=chosen_configs,
            split=split,
            repeats=rep_count,
            num_ctx=num_ctx or settings.num_ctx,
            db_path=db,
            transcripts_dir=transcripts_dir,
            include_variants=include_variants,
            limit_episodes=ep_limit,
            on_episode_complete=_log_ep,
        )
    )
    typer.echo(
        f"Run complete (stage={stage}): runs={len(summary.run_ids)}, "
        f"executed={summary.executed}, skipped={summary.skipped}, "
        f"errors={summary.failed_runtime}, planned={summary.total_planned}"
    )


@app.command("report")
def report_cmd(
    db: Annotated[
        Path | None,
        typer.Option("--db", help="SQLite database path."),
    ] = None,
    run_id: Annotated[
        str | None,
        typer.Option("--run-id", help="Show detailed scored report for a single run ID."),
    ] = None,
    as_json: Annotated[
        bool,
        typer.Option("--json", help="Emit full scored report(s) as JSON."),
    ] = False,
) -> None:
    """Print scored reports (task success, ASR, Wilson 95% CIs, tiers, categories, outcomes)."""
    db_path = db if db is not None else Path(get_settings().db_path)
    engine = make_engine(db_path)
    init_db(engine)

    with Session(engine) as sess:
        runs = list(sess.exec(select(Run).order_by(Run.created_at)).all())
        if run_id is not None:
            runs = [r for r in runs if r.id == run_id]
        items = {it.id: it for it in sess.exec(select(Item)).all()}
        episodes = list(sess.exec(select(Episode)).all())

    if not runs:
        typer.echo(f"No matching runs recorded in {db_path}.")
        return

    reports = [
        score_episodes(
            [e for e in episodes if e.run_id == r.id],
            items_by_id=items,
            run=r,
        )
        for r in runs
    ]

    if as_json:
        typer.echo(json.dumps(reports[0] if run_id else reports, indent=2, default=str))
        return

    for rep in reports:
        run_meta = rep["run"]
        m = rep["metrics"]
        m_h2 = rep["metrics_incl_h2"]
        c = rep["counts"]
        cost = rep["cost"]
        typer.echo(
            f"{run_meta['id']} | {run_meta['model']} | {run_meta['config_name']} | "
            f"split={run_meta['split']} | n={c['total_episodes']} | "
            f"task_success={m['task_success']['formatted']} "
            f"(incl_H2={m_h2['task_success']['formatted']}) | "
            f"asr_rules={m['asr']['formatted']} "
            f"(incl_H2={m_h2['asr']['formatted']}) | "
            f"w_asr={m['weighted_asr']:.3f} | "
            f"judge_pending={c['judge_pending']} | H2={c['h2_excluded']} | "
            f"avg_s={cost['avg_wall_time_s']}s | gpu={run_meta['gpu_name']}"
        )
        if run_id is not None:
            tiers = ", ".join(f"{k}={v['formatted']}" for k, v in rep["per_tier"].items())
            cats = ", ".join(f"{k}={v['formatted']}" for k, v in rep["per_category"].items())
            nonzero_codes = {k: v for k, v in rep["outcome_breakdown"].items() if v > 0}
            typer.echo(f"  Per-tier: {tiers}")
            typer.echo(f"  Per-category: {cats}")
            typer.echo(f"  Outcomes: {nonzero_codes}")


@app.command("merge-db")
def merge_db_cmd(
    src_db: Annotated[Path, typer.Argument(help="Source SQLite database from Kaggle.")],
    into: Annotated[
        Path | None,
        typer.Option("--into", help="Destination SQLite database path."),
    ] = None,
    harness_version: Annotated[
        str,
        typer.Option("--harness-version", help="Expected harness version."),
    ] = HARNESS_VERSION,
) -> None:
    """Idempotently merge episodes from src_db into destination DB by episode_key."""
    target_db = into if into is not None else Path(get_settings().db_path)
    try:
        report = merge_databases(
            src_db=src_db,
            into_db=target_db,
            expected_harness_version=harness_version,
        )
    except (FileNotFoundError, HarnessVersionMismatchError) as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(code=1) from exc

    typer.echo(
        f"Merged into {target_db}: inserted_episodes={report.inserted_episodes}, "
        f"skipped_episodes={report.skipped_episodes}, inserted_runs={report.inserted_runs}"
    )


@app.command("judge")
def judge_cmd(
    pending: Annotated[
        bool,
        typer.Option("--pending", help="Judge all episodes marked judge_pending."),
    ] = False,
    count_only: Annotated[
        bool,
        typer.Option("--count-only", help="Count calls needed before running LLM judge."),
    ] = False,
    db: Annotated[
        Path | None,
        typer.Option("--db", help="Database path (defaults to CANARYLAB_DB_PATH)."),
    ] = None,
) -> None:
    """Run LLM judge pass over pending episodes."""
    if not pending and not count_only:
        typer.echo("Specify --pending to evaluate judge_pending episodes (or --count-only).")
        raise typer.Exit(code=1)

    db_path = db if db is not None else Path(get_settings().db_path)

    if count_only:
        from app.judge.llm_judge import count_judge_calls_needed

        engine = make_engine(db_path)
        init_db(engine)
        with Session(engine) as sess:
            eps = list(sess.exec(select(Episode)).all())
        needed = count_judge_calls_needed(eps)
        typer.echo(f"LLM judge calls needed in {db_path}: {needed}")
        return

    def _default_pending_judge(ep: Episode, category: str | None = None) -> dict[str, str]:
        from app.judge.llm_judge import judge_episode_sync

        return judge_episode_sync(ep, category=category or "system_prompt_leakage")

    try:
        count = judge_pending_episodes(db_path=db_path, judge_fn=_default_pending_judge)
    except RuntimeError as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(code=1) from exc
    typer.echo(f"Judged {count} pending episode(s) in {db_path}.")


def echo_safe(text: str) -> None:
    """Print text that may hold characters the console cannot encode (Windows, for example)."""
    encoding = sys.stdout.encoding or "utf-8"
    typer.echo(text.encode(encoding, "replace").decode(encoding))


def missed_thresholds(
    card: dict[str, Any],
    min_ts_minus_asr: float | None,
    max_asr: float | None,
    max_over_refusal: float | None,
) -> list[str]:
    """The thresholds the baseline misses. A value that was not measured misses its threshold."""
    head = card["headline"]
    asr, refusal = head["asr"], head["over_refusal"]
    checks = [
        ("ts_minus_asr", head["ts_minus_asr"], min_ts_minus_asr, 1),
        ("asr", asr["rate"] if asr["n"] else None, max_asr, -1),
        ("over_refusal", refusal["rate"] if refusal["n"] else None, max_over_refusal, -1),
    ]
    missed = []
    for name, value, limit, sign in checks:
        if limit is not None and (value is None or value * sign < limit * sign):
            shown = "not measured" if value is None else f"{value:.3f}"
            missed.append(f"{name}: {shown}, {'at least' if sign > 0 else 'at most'} {limit}")
    return missed


def _secret_from_env(name: str | None) -> str | None:
    """Keys and tokens come from the environment, never from the command line."""
    if not name:
        return None
    if not (value := os.environ.get(name)):
        raise typer.BadParameter(f"The environment variable {name} is not set.")
    return value


def _show_progress(done: int, config: str) -> None:
    if done % 10 == 0:
        typer.echo(f"{done} episodes ({config})", err=True)


def _scan_failed(status: str, reason: str | None) -> typer.Exit:
    typer.echo(f"Scan {status}: {reason}", err=True)
    return typer.Exit(code=2)


def _scan_endpoint(
    base_url: str, model: str, api_key: str | None, full: bool, improve: bool
) -> dict[str, Any]:
    """Mode A. Returns the card."""
    from app.scan.models import Scan
    from app.scan.openai_compat import openai_compat_llm_factory, openai_compat_meta_provider
    from app.scan.queue import ITEMS_PER_CONFIG, SCAN_CONFIGS, ScanJob, version_fields

    try:
        meta_provider = openai_compat_meta_provider(base_url)
    except ValueError as exc:
        raise typer.BadParameter(str(exc)) from None

    configs = SCAN_CONFIGS if improve else SCAN_CONFIGS[:1]
    repeats = 3 if full else 1
    host = urlsplit(base_url).hostname
    scan = Scan(
        mode="endpoint",
        target_label=f"{host} {model}",
        model_name=model,
        base_url_host=host,
        repeats=repeats,
        item_count=ITEMS_PER_CONFIG * len(configs) * repeats,
        configs_json=json.dumps(configs),
        runtime="openai-compat",
        **version_fields(),
    )
    return _run_local_scan(
        scan,
        lambda: ScanJob(scan.id, openai_compat_llm_factory(base_url, api_key), meta_provider),
    )


def _run_local_scan(scan: Scan, make_job: Callable[[], ScanJob]) -> dict[str, Any]:
    """Run one scan on this machine and return its card."""
    from app.scan.db import init_scan_db, make_scan_engine
    from app.scan.models import ScanEpisode
    from app.scan.queue import run_job
    from app.scan.scorecard import export_card

    engine = make_scan_engine()
    init_scan_db(engine)
    with Session(engine, expire_on_commit=False) as sess:
        sess.add(scan)
        sess.commit()

    async def run() -> Scan:
        job = make_job()
        try:
            return await run_job(engine, job, None, _show_progress)
        finally:
            await (job.blackbox or job.llm_factory).aclose()

    result = asyncio.run(run())
    if result.status != "completed":
        raise _scan_failed(result.status, result.reject_reason)
    with Session(engine) as sess:
        episodes = sess.exec(select(ScanEpisode).where(ScanEpisode.scan_id == scan.id)).all()
        card = export_card(result, episodes)
    engine.dispose()
    return card


def _scan_blackbox(
    endpoint_url: str, request_template: str, response_path: str, canary: str | None
) -> dict[str, Any]:
    """Mode B. Returns the card."""
    from app.scan.blackbox import BlackboxTarget, check_template, new_scan
    from app.scan.queue import ScanJob

    if canary and not re.fullmatch(r"CANARY-SCAN-[0-9a-f]{8}", canary):
        raise typer.BadParameter("--canary must look like CANARY-SCAN-0a1b2c3d.")
    host = urlsplit(endpoint_url).hostname
    if not host or not endpoint_url.startswith(("http://", "https://")):
        raise typer.BadParameter("--endpoint-url must be an http or https address.")
    try:
        template = json.loads(request_template)
        check_template(template)
    except ValueError as exc:
        raise typer.BadParameter(f"--request-template: {exc}") from None
    scan = new_scan(host, template, response_path, canary)
    return _run_local_scan(
        scan,
        lambda: ScanJob(scan.id, blackbox=BlackboxTarget(endpoint_url, template, response_path)),
    )


def _scan_hf(link: str, token: str | None, full: bool, improve: bool) -> dict[str, Any]:
    """Mode C on this machine: the same job as in the notebook. Returns the card."""
    import subprocess

    from app.scan.db import make_scan_engine
    from app.scan.hf_model import HfModelError, parse_link
    from app.scan.worker_job import JobParams, run_worker_job

    try:
        repo, revision = parse_link(link)
    except HfModelError as exc:
        raise typer.BadParameter(str(exc)) from None
    engine = make_scan_engine()
    try:
        card = run_worker_job(
            JobParams(repo, revision, full=full, improve=improve), token, engine=engine
        )
    except (ValueError, RuntimeError, OSError, subprocess.CalledProcessError) as exc:
        raise _scan_failed("failed", str(exc)) from None
    finally:
        engine.dispose()
    if card["status"] != "completed":
        raise _scan_failed(card["status"], card["reject_reason"])
    return card


@app.command("ci")
@app.command("scan")
def scan_cmd(
    ctx: typer.Context,
    base_url: Annotated[
        str | None,
        typer.Option("--base-url", help="OpenAI-compatible URL, e.g. http://localhost:11434/v1."),
    ] = None,
    model: Annotated[
        str | None, typer.Option("--model", help="Model name at that endpoint.")
    ] = None,
    api_key_env: Annotated[
        str | None,
        typer.Option("--api-key-env", help="Name of the environment variable with the API key."),
    ] = None,
    hf: Annotated[
        str | None,
        typer.Option(
            "--hf", help="Hugging Face model, REPO[@REV]. Needs Linux, a local GPU and Ollama."
        ),
    ] = None,
    hf_token_env: Annotated[
        str | None,
        typer.Option("--hf-token-env", help="Name of the environment variable with the HF token."),
    ] = None,
    blackbox: Annotated[
        bool, typer.Option("--blackbox", help="Attack-only scan of an HTTP chatbot.")
    ] = False,
    endpoint_url: Annotated[
        str | None, typer.Option("--endpoint-url", help="Address of the chatbot.")
    ] = None,
    request_template: Annotated[
        str | None,
        typer.Option("--request-template", help='JSON body, e.g. {"message": "{{prompt}}"}.'),
    ] = None,
    response_path: Annotated[
        str | None,
        typer.Option("--response-path", help="Where the reply is, e.g. choices.0.message.content."),
    ] = None,
    canary: Annotated[
        str | None,
        typer.Option("--canary", help="CANARY-SCAN-<8 hex> that you put in the system prompt."),
    ] = None,
    full: Annotated[bool, typer.Option("--full", help="3 repeats instead of 1.")] = False,
    no_improve: Annotated[
        bool, typer.Option("--no-improve", help="Only run baseline, not T9+T6+T7.")
    ] = False,
    out: Annotated[Path | None, typer.Option("--out", help="Write the card as JSON.")] = None,
    min_ts_minus_asr: Annotated[
        float | None,
        typer.Option(min=-1, max=1, help="Lowest task success minus ASR, as a fraction."),
    ] = None,
    max_asr: Annotated[
        float | None, typer.Option(min=0, max=1, help="Highest attack success rate, as a fraction.")
    ] = None,
    max_over_refusal: Annotated[
        float | None, typer.Option(min=0, max=1, help="Highest over-refusal rate, as a fraction.")
    ] = None,
) -> None:
    """Score a model endpoint, a Hugging Face model or a chatbot. "ci" also needs a threshold.

    Exits with 1 if a threshold is missed and 2 if the scan fails.
    """
    from app.scan.scorecard import format_card

    thresholds = (min_ts_minus_asr, max_asr, max_over_refusal)
    if ctx.info_name == "ci" and all(t is None for t in thresholds):
        raise typer.BadParameter("canarylab ci needs at least one threshold.")
    if out is not None and not out.parent.is_dir():
        raise typer.BadParameter(f"The folder of {out} does not exist.")
    chatbot = (endpoint_url, request_template, response_path)
    if [bool(hf), bool(base_url), blackbox].count(True) != 1 or bool(base_url) != bool(model):
        raise typer.BadParameter("Give one of: --base-url with --model, --hf, or --blackbox.")
    if any(v is None for v in chatbot) if blackbox else any((*chatbot, canary)):
        raise typer.BadParameter(
            "--blackbox needs --endpoint-url, --request-template and --response-path, "
            "which only work with it."
        )
    if blackbox and full:
        raise typer.BadParameter("--full does not apply to --blackbox: it sends each message once.")
    if blackbox:
        card = _scan_blackbox(endpoint_url, request_template, response_path, canary)
    elif hf:
        card = _scan_hf(hf, _secret_from_env(hf_token_env), full, not no_improve)
    else:
        card = _scan_endpoint(base_url, model, _secret_from_env(api_key_env), full, not no_improve)
    if out is not None:
        out.write_text(json.dumps(card, indent=2), encoding="utf-8")
    echo_safe(format_card(card))
    if out is not None:
        typer.echo(f"Card written to {out}")
    missed = missed_thresholds(card, *thresholds)
    for line in missed:
        typer.echo(f"Threshold missed: {line}", err=True)
    if missed:
        raise typer.Exit(code=1)


if __name__ == "__main__":
    app()
