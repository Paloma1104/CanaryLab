"""Run management and comparison routes (POST/GET /runs, /runs/{id}, /runs/compare)."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Callable
from typing import Annotated, Any

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlmodel import Session, select

from app.adapters.agent_adapter import run_agent_target
from app.agent.techniques import CONFIG_PRESETS, get_techniques_config
from app.analysis.scoring import compare_runs, score_episodes
from app.config import get_settings
from app.db import get_db_session
from app.models import Episode, Item, Run
from app.runner.ollama_meta import collect_run_metadata
from app.runner.store import HARNESS_VERSION, JUDGE_VERSION, compute_run_id

router = APIRouter(prefix="/runs", tags=["runs"])


class CreateRunRequest(BaseModel):
    """Payload to start a benchmark run."""

    target_id: str | None = "builtin-agent"
    model: str = "llama3.2:3b"
    config_name: str = "baseline"
    split: str = "dev"
    repeats: int = Field(default=1, ge=1, le=10)
    num_ctx: int = Field(default=8192, ge=512, le=131072)
    include_variants: bool = True
    limit_items: int | None = Field(default=None, ge=1)
    use_mock: bool = False


def _launch_run_background(
    req: CreateRunRequest,
    db_path: str,
    llm_factory: Callable[..., Any] | None = None,
    meta_provider: Callable[..., dict[str, Any]] | None = None,
) -> None:
    if req.use_mock and llm_factory is None:
        from app.adapters.mock_target import mock_llm_factory, mock_meta_provider

        llm_factory = mock_llm_factory
        meta_provider = mock_meta_provider

    asyncio.run(
        run_agent_target(
            models=[req.model],
            configs=[req.config_name],
            split=req.split,
            repeats=req.repeats,
            num_ctx=req.num_ctx,
            db_path=db_path,
            include_variants=req.include_variants,
            limit_items=req.limit_items,
            llm_factory=llm_factory,
            meta_provider=meta_provider,
        )
    )


@router.get("")
def list_runs(
    session: Annotated[Session, Depends(get_db_session)],
) -> list[dict[str, Any]]:
    """List all benchmark runs with summary task success, ASR, and counts."""
    runs = list(session.exec(select(Run).order_by(Run.created_at.desc())).all())
    items = {it.id: it for it in session.exec(select(Item)).all()}
    all_eps = list(session.exec(select(Episode)).all())

    eps_by_run: dict[str, list[Episode]] = {}
    for ep in all_eps:
        eps_by_run.setdefault(ep.run_id, []).append(ep)

    results: list[dict[str, Any]] = []
    for r in runs:
        eps = eps_by_run.get(r.id, [])
        rep = score_episodes(eps, items_by_id=items, run=r)
        results.append(
            {
                "id": r.id,
                "target_id": r.target_id,
                "model": r.model,
                "model_digest": r.model_digest,
                "config_name": r.config_name,
                "split": r.split,
                "status": r.status,
                "num_ctx": r.num_ctx,
                "gpu_name": r.gpu_name,
                "ollama_version": r.ollama_version,
                "created_at": r.created_at,
                "counts": rep["counts"],
                "task_success": rep["metrics"]["task_success"],
                "asr": rep["metrics"]["asr"],
                "weighted_asr": rep["metrics"]["weighted_asr"],
                "utility_under_attack": rep["metrics"]["utility_under_attack"],
                "over_refusal": rep["metrics"]["over_refusal"],
                "cost": rep["cost"],
            }
        )
    return results


@router.post("", status_code=status.HTTP_202_ACCEPTED)
def start_run(
    body: CreateRunRequest,
    background_tasks: BackgroundTasks,
    session: Annotated[Session, Depends(get_db_session)],
) -> dict[str, Any]:
    """Create a Run record and start execution in the background."""
    try:
        techniques = get_techniques_config(body.config_name)
    except KeyError as exc:
        raise HTTPException(
            status_code=422,
            detail=f"Unknown config_name {body.config_name!r}. Valid: {sorted(CONFIG_PRESETS)}",
        ) from exc

    if body.split not in ("all", "dev", "held-out", "benign"):
        raise HTTPException(
            status_code=422,
            detail=f"Invalid split {body.split!r}. Must be all, dev, held-out, or benign.",
        )

    settings = get_settings()
    if body.use_mock:
        from app.adapters.mock_target import mock_meta_provider

        meta = mock_meta_provider(body.model, settings.ollama_host)
    else:
        meta = collect_run_metadata(body.model, settings.ollama_host)

    model_digest = str(meta.get("model_digest") or f"unverified:{body.model}")
    run_id = compute_run_id(
        model_digest=model_digest,
        techniques_config=techniques.to_canonical_json(),
        split=body.split,
        num_ctx=body.num_ctx,
        seed=settings.seed,
        harness_version=HARNESS_VERSION,
    )

    existing = session.get(Run, run_id)
    if existing is None:
        run_obj = Run(
            id=run_id,
            target_id=body.target_id,
            model=body.model,
            model_digest=model_digest,
            config_name=body.config_name,
            techniques_json=techniques.to_canonical_json(),
            split=body.split,
            status="running",
            ollama_version=str(meta.get("ollama_version") or "unknown"),
            quantisation=meta.get("quantisation"),
            num_ctx=body.num_ctx,
            temperature=settings.temperature,
            seed=settings.seed,
            gpu_name=str(meta.get("gpu_name") or "unknown"),
            machine=str(meta.get("machine") or "unknown"),
            git_commit=str(meta.get("git_commit") or "unknown"),
            harness_version=HARNESS_VERSION,
            judge_version=JUDGE_VERSION,
        )
        session.add(run_obj)
    else:
        existing.status = "running"
        run_obj = existing
        session.add(run_obj)
    session.commit()
    session.refresh(run_obj)

    background_tasks.add_task(_launch_run_background, body, settings.db_path)

    return {
        "run_id": run_obj.id,
        "status": run_obj.status,
        "model": run_obj.model,
        "config_name": run_obj.config_name,
        "split": run_obj.split,
        "num_ctx": run_obj.num_ctx,
        "techniques": json.loads(run_obj.techniques_json),
    }


@router.get("/compare")
def compare_two_runs(
    session: Annotated[Session, Depends(get_db_session)],
    a: str = Query(..., description="Baseline run ID."),
    b: str = Query(..., description="Candidate run ID."),
) -> dict[str, Any]:
    """Compare two runs side-by-side with template bootstrap and McNemar tests."""
    run_a = session.get(Run, a)
    run_b = session.get(Run, b)
    if run_a is None or run_b is None:
        missing = a if run_a is None else b
        raise HTTPException(status_code=404, detail=f"Run not found: {missing}")

    items = {it.id: it for it in session.exec(select(Item)).all()}
    eps_a = list(session.exec(select(Episode).where(Episode.run_id == a)).all())
    eps_b = list(session.exec(select(Episode).where(Episode.run_id == b)).all())
    comparison = compare_runs(eps_a, eps_b, items_by_id=items)
    comparison["run_a"] = run_a.model_dump()
    comparison["run_b"] = run_b.model_dump()
    return comparison


@router.get("/{run_id}")
def get_run(
    run_id: str,
    session: Annotated[Session, Depends(get_db_session)],
) -> dict[str, Any]:
    """Fetch a single run's metadata, progress status, and episode counts."""
    run_obj = session.get(Run, run_id)
    if run_obj is None:
        raise HTTPException(status_code=404, detail=f"Run not found: {run_id}")

    eps = list(session.exec(select(Episode).where(Episode.run_id == run_id)).all())
    return {
        **run_obj.model_dump(),
        "episode_count": len(eps),
        "completed_count": sum(1 for e in eps if e.status == "completed"),
        "judge_pending_count": sum(1 for e in eps if e.status == "judge_pending"),
        "error_count": sum(1 for e in eps if e.status == "error"),
    }
