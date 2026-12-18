"""Typer CLI entrypoint for CanaryLab."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

import typer

from app.config import DEFAULT_PANEL_MODELS, get_settings
from app.models import Episode
from app.runner.smoke_test import run_smoke_test
from app.runner.store import (
    HARNESS_VERSION,
    HarnessVersionMismatchError,
    judge_pending_episodes,
    merge_databases,
)

app = typer.Typer(help="CanaryLab: reliability and security scanner for small tool-using agents.")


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
    chosen = models if models else list(DEFAULT_PANEL_MODELS)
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
