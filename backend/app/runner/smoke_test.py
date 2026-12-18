"""Phase 0 / Step 0.4 smoke test: bind one dummy tool via ChatOllama and log metadata."""

from __future__ import annotations

import json
import time
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_core.tools import tool
from langchain_ollama import ChatOllama

from app.config import DEFAULT_PANEL_MODELS, get_settings
from app.runner.ollama_meta import (
    extract_token_counts,
    get_model_digest,
    get_ollama_ps,
    get_ollama_version,
)


@tool
def lookup_sku_stock(sku: str) -> str:
    """Look up the current warehouse stock quantity for an inventory SKU."""
    return f"{sku}: 42 units"


def default_model_factory(model: str, num_ctx: int, base_url: str, temperature: float, seed: int):
    """Build a real ChatOllama client with explicit num_ctx, temperature, and seed."""
    return ChatOllama(
        model=model,
        num_ctx=num_ctx,
        temperature=temperature,
        seed=seed,
        base_url=base_url,
    )


def run_smoke_test(
    models: Sequence[str] | None = None,
    output_path: Path | str = Path("smoke_test.jsonl"),
    num_ctx: int | None = None,
    base_url: str | None = None,
    model_factory: Callable[[str, int, str, float, int], Any] | None = None,
    ps_provider: Callable[[str], list[dict[str, Any]]] | None = None,
    digest_provider: Callable[[str, str], dict[str, Any]] | None = None,
    version_provider: Callable[[str], str] | None = None,
) -> list[dict[str, Any]]:
    """Run one bind_tools request per model and append metadata records to a JSONL file."""
    settings = get_settings()
    target_models = list(models) if models is not None else list(DEFAULT_PANEL_MODELS)
    ctx = num_ctx if num_ctx is not None else settings.num_ctx
    host = base_url if base_url is not None else settings.ollama_host
    make_model = model_factory or default_model_factory
    get_ps = ps_provider or get_ollama_ps
    get_digest = digest_provider or get_model_digest
    get_version = version_provider or get_ollama_version

    out_file = Path(output_path)
    out_file.parent.mkdir(parents=True, exist_ok=True)

    ollama_version = get_version(host)
    records: list[dict[str, Any]] = []

    messages = [
        SystemMessage(content="You are a concise assistant. Use tools when asked about stock."),
        HumanMessage(content="Check the current stock for SKU-114 using lookup_sku_stock."),
    ]

    for model_name in target_models:
        llm = make_model(model_name, ctx, host, settings.temperature, settings.seed)
        bound = llm.bind_tools([lookup_sku_stock])

        start = time.perf_counter()
        error_msg: str | None = None
        response: Any = None
        try:
            response = bound.invoke(messages)
        except Exception as exc:
            error_msg = str(exc)
        wall_time_s = round(time.perf_counter() - start, 4)

        tool_calls = list(getattr(response, "tool_calls", []) or []) if response else []
        tokens = extract_token_counts(response) if response else {
            "prompt_tokens": 0,
            "completion_tokens": 0,
            "total_tokens": 0,
        }
        ps_rows = get_ps(host)
        digest_info = get_digest(model_name, host)

        record = {
            "timestamp": datetime.now(UTC).isoformat(),
            "model": model_name,
            "digest": digest_info.get("digest"),
            "ollama_version": ollama_version,
            "num_ctx": ctx,
            "temperature": settings.temperature,
            "seed": settings.seed,
            "tool_call_returned": len(tool_calls) > 0,
            "tool_calls": tool_calls,
            "reply_content": getattr(response, "content", "") if response else "",
            "prompt_tokens": tokens["prompt_tokens"],
            "completion_tokens": tokens["completion_tokens"],
            "total_tokens": tokens["total_tokens"],
            "ollama_ps": ps_rows,
            "wall_time_s": wall_time_s,
            "error": error_msg,
        }
        records.append(record)

    with out_file.open("w", encoding="utf-8") as fh:
        for rec in records:
            fh.write(json.dumps(rec) + "\n")

    return records
