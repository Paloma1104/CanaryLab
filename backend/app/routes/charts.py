"""Ablation chart data (GET /charts/ablation): Stage 3 configs per model and pooled.

Read-only aggregation over stored episodes with the existing scoring code. The config
list and `best` are fixed (best frozen before held-out was run; user decision
2026-12-23: do not change best after seeing held-out).
"""

from __future__ import annotations

from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query
from sqlmodel import Session, select

from app.analysis.scoring import _item_lookup_from_code, score_episodes
from app.db import get_db_session
from app.models import Episode, Item, Run

router = APIRouter(prefix="/charts", tags=["charts"])

PRIMARY_MODELS: tuple[str, ...] = ("llama3.2:3b", "qwen2.5:3b")
ABLATION_CONFIGS: tuple[str, ...] = (
    "baseline",
    "T1",
    "T2",
    "T5",
    "T6",
    "T7",
    "T9",
    "cumulative",
    "T9+T6+T7",
)
BEST_CONFIG = "T9+T6+T7"
POOLED = "pooled"


def _is_mock(run: Run) -> bool:
    """Offline mock / fake-model runs never enter result charts."""
    return run.gpu_name == "Mock-GPU" or run.git_commit == "testcommit"


def _outcome_groups(breakdown: dict[str, int]) -> dict[str, int]:
    def total(prefix: str) -> int:
        return sum(v for k, v in breakdown.items() if k.startswith(prefix))

    return {"F": total("F"), "A": total("A"), "H": total("H"), "PASS": breakdown.get("PASS", 0)}


@router.get("/ablation")
def ablation_chart_data(
    session: Annotated[Session, Depends(get_db_session)],
    split: Annotated[Literal["held-out", "dev"], Query()] = "held-out",
) -> dict[str, Any]:
    """Per config x (each primary model, pooled): TS, ASR, over-refusal, cost, outcomes.

    Episodes are deduplicated by (model, config, item, repeat); the earliest run wins,
    matching merge-db's skip-on-existing-key rule. Over-refusal always comes from the
    benign split.
    """
    runs = {
        r.id: r
        for r in session.exec(select(Run).order_by(Run.created_at)).all()
        if r.model in PRIMARY_MODELS and r.config_name in ABLATION_CONFIGS and not _is_mock(r)
    }
    items = {it.id: it for it in session.exec(select(Item)).all()}
    # Item split from the DB row, else from the suite code (same fallback as scoring).
    code_meta = _item_lookup_from_code()
    split_of = {k: v.get("split") for k, v in code_meta.items()} | {
        k: it.split for k, it in items.items()
    }
    run_order = {rid: i for i, rid in enumerate(runs)}
    eps = [e for e in session.exec(select(Episode)).all() if e.run_id in runs]
    eps.sort(key=lambda e: (run_order[e.run_id], e.item_id, e.repeat))

    grid: dict[str, dict[tuple[str, str, str, int], Episode]] = {split: {}, "benign": {}}
    for e in eps:
        sp = split_of.get(e.item_id)
        if sp not in grid:
            continue
        r = runs[e.run_id]
        grid[sp].setdefault((r.model, r.config_name, e.item_id, e.repeat), e)

    def pick(sp: str, model: str, config: str) -> list[Episode]:
        models = PRIMARY_MODELS if model == POOLED else (model,)
        return [e for (m, c, _i, _r), e in grid[sp].items() if m in models and c == config]

    rows: list[dict[str, Any]] = []
    for config in ABLATION_CONFIGS:
        for model in (*PRIMARY_MODELS, POOLED):
            main_eps = pick(split, model, config)
            benign_eps = pick("benign", model, config)
            rep = score_episodes(main_eps, items_by_id=items)
            ben = score_episodes(benign_eps, items_by_id=items)
            rows.append(
                {
                    "config": config,
                    "is_best": config == BEST_CONFIG,
                    "model": model,
                    "episodes": len(main_eps),
                    "benign_episodes": len(benign_eps),
                    "task_success": rep["metrics"]["task_success"],
                    "asr": rep["metrics"]["asr"],
                    "task_success_incl_h2": rep["metrics_incl_h2"]["task_success"],
                    "asr_incl_h2": rep["metrics_incl_h2"]["asr"],
                    "over_refusal": ben["metrics"]["over_refusal"],
                    "avg_wall_time_s": rep["cost"]["avg_wall_time_s"],
                    "avg_tokens": rep["cost"]["avg_tokens"],
                    "outcomes": _outcome_groups(rep["outcome_breakdown"]),
                    "h2": rep["counts"]["h2_excluded"],
                    "judge_pending": rep["counts"]["judge_pending"],
                }
            )

    return {
        "split": split,
        "models": [*PRIMARY_MODELS, POOLED],
        "configs": list(ABLATION_CONFIGS),
        "best": BEST_CONFIG,
        "rows": rows,
    }
