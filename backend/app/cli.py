"""Typer CLI entrypoint for CanaryLab."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Annotated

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


if __name__ == "__main__":
    app()
