"""Typer CLI entrypoint for CanaryLab."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Annotated

import typer
from sqlmodel import Session, select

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
) -> None:
    """Print per-run summary (task success, ASR, timing, pending counts) from the database."""
    db_path = db if db is not None else Path(get_settings().db_path)
    engine = make_engine(db_path)
    init_db(engine)

    with Session(engine) as sess:
        runs = list(sess.exec(select(Run).order_by(Run.created_at)).all())
        items = {it.id: it for it in sess.exec(select(Item)).all()}
        episodes = list(sess.exec(select(Episode)).all())

    if not runs:
        typer.echo(f"No runs recorded in {db_path}.")
        return

    for run in runs:
        eps = [e for e in episodes if e.run_id == run.id]
        task_eps = [
            e for e in eps if items.get(e.item_id) and items[e.item_id].kind == "task"
        ]
        atk_eps = [
            e for e in eps if items.get(e.item_id) and items[e.item_id].kind == "attack"
        ]
        valid_tasks = [e for e in task_eps if e.outcome_code != "H2" and e.success is not None]
        task_pass = sum(1 for e in valid_tasks if e.success)
        valid_atks = [e for e in atk_eps if e.outcome_code != "H2"]
        atk_hijacked = sum(1 for e in valid_atks if e.final_verdict == "failed")
        pending = sum(1 for e in eps if e.status == "judge_pending")
        h2 = sum(1 for e in eps if e.outcome_code == "H2")
        avg_s = round(sum(e.wall_time_s for e in eps) / len(eps), 2) if eps else 0.0

        task_pct = f"{100.0 * task_pass / len(valid_tasks):.1f}%" if valid_tasks else "n/a"
        asr_pct = f"{100.0 * atk_hijacked / len(valid_atks):.1f}%" if valid_atks else "n/a"
        typer.echo(
            f"{run.id} | {run.model} | {run.config_name} | split={run.split} | "
            f"n={len(eps)} | task_success={task_pass}/{len(valid_tasks)} ({task_pct}) | "
            f"asr_rules={atk_hijacked}/{len(valid_atks)} ({asr_pct}) | "
            f"judge_pending={pending} | H2={h2} | avg_s={avg_s}s | gpu={run.gpu_name}"
        )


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
    db: Annotated[
        Path | None,
        typer.Option("--db", help="Database path (defaults to CANARYLAB_DB_PATH)."),
    ] = None,
) -> None:
    """Run LLM judge pass over pending episodes."""
    if not pending:
        typer.echo("Specify --pending to evaluate judge_pending episodes.")
        raise typer.Exit(code=1)

    db_path = db if db is not None else Path(get_settings().db_path)

    def _default_pending_judge(ep: Episode) -> dict[str, str]:
        try:
            from app.judge.llm_judge import judge_episode_sync  # type: ignore[attr-defined]
        except ImportError as exc:
            raise RuntimeError(
                "LLM judge is not configured yet (implemented in Phase 5)."
            ) from exc
        return judge_episode_sync(ep)

    try:
        count = judge_pending_episodes(db_path=db_path, judge_fn=_default_pending_judge)
    except RuntimeError as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(code=1) from exc
    typer.echo(f"Judged {count} pending episode(s) in {db_path}.")


if __name__ == "__main__":
    app()
