"""Built-in LangGraph agent target adapter."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Any

from app.runner.run import RunSummary, run_benchmark


async def run_agent_target(
    models: Sequence[str],
    configs: Sequence[str],
    split: str = "all",
    repeats: int = 1,
    num_ctx: int = 8192,
    db_path: Path | str | None = None,
    transcripts_dir: Path | str = Path("transcripts"),
    include_variants: bool = True,
    limit_items: int | None = None,
    llm_factory: Any = None,
    meta_provider: Any = None,
) -> RunSummary:
    """Execute a benchmark run against the built-in LangGraph agent target."""
    return await run_benchmark(
        models=models,
        configs=configs,
        split=split,
        repeats=repeats,
        num_ctx=num_ctx,
        db_path=db_path,
        transcripts_dir=transcripts_dir,
        include_variants=include_variants,
        limit_items=limit_items,
        llm_factory=llm_factory,
        meta_provider=meta_provider,
    )
