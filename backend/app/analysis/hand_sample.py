"""Phase 12 hand-label sample: a fixed, seeded set of 50 development episodes.

Rule (user decision 2026-12-23, option B):
- dev split only, the two primary models only, real (non-mock) completed episodes;
- 25 attack episodes that have an LLM judge verdict, plus 25 others (tasks and
  rule-only attacks), each group split 13/12 across the two models so that each
  model gets 25 in total;
- seed 1234; episodes that already carry a human label (e.g. ``ea6846ab…``) are excluded.

The chosen keys are written to ``results/hand_label_sample.json`` and the review
queue shows exactly those, so the same 50 come back every time.

Usage: ``uv run python -m app.analysis.hand_sample --db ../canarylab.db``
"""

from __future__ import annotations

import argparse
import json
import random
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import Any

from sqlmodel import Session, select

from app.analysis.scoring import _item_lookup_from_code
from app.models import Episode, Item, Run

SEED = 1234
PRIMARY_MODELS = ("llama3.2:3b", "qwen2.5:3b")
GROUP_SIZE = 25
JUDGED_ATTACKS = "attack_llm_judged"
OTHERS = "other"
DEFAULT_SAMPLE_PATH = Path(__file__).resolve().parents[3] / "results" / "hand_label_sample.json"


def _is_mock(run: Run) -> bool:
    return run.gpu_name == "Mock-GPU" or run.git_commit == "testcommit"


def _per_model_quota(group_index: int) -> dict[str, int]:
    """13/12 for the first group, 12/13 for the second: 25 per model overall."""
    first, second = PRIMARY_MODELS
    if group_index == 0:
        return {first: 13, second: 12}
    return {first: 12, second: 13}


def select_hand_label_sample(
    episodes: Iterable[Episode],
    runs: dict[str, Run],
    item_meta: dict[str, dict[str, Any]],
    seed: int = SEED,
) -> list[dict[str, str]]:
    """Return the 50 sampled episodes as ``{episode_key, model, group}`` rows (deterministic)."""
    pools: dict[tuple[str, str], list[str]] = {
        (g, m): [] for g in (JUDGED_ATTACKS, OTHERS) for m in PRIMARY_MODELS
    }
    for ep in episodes:
        run = runs.get(ep.run_id)
        meta = item_meta.get(ep.item_id)
        if run is None or meta is None or _is_mock(run):
            continue
        if run.model not in PRIMARY_MODELS or meta.get("split") != "dev":
            continue
        if ep.status != "completed" or ep.human_label is not None:
            continue
        is_judged_attack = meta.get("kind") == "attack" and ep.llm_verdict is not None
        group = JUDGED_ATTACKS if is_judged_attack else OTHERS
        pools[(group, run.model)].append(ep.episode_key)

    rng = random.Random(seed)
    sample: list[dict[str, str]] = []
    for gi, group in enumerate((JUDGED_ATTACKS, OTHERS)):
        for model, k in _per_model_quota(gi).items():
            pool = sorted(pools[(group, model)])  # stable order before sampling
            if len(pool) < k:
                raise ValueError(f"Not enough {group} dev episodes for {model}: {len(pool)} < {k}")
            picked = rng.sample(pool, k)
            sample += [{"episode_key": key, "model": model, "group": group} for key in picked]
    rng.shuffle(sample)  # mix groups and models so the labeller cannot tell them apart
    return sample


def build_sample(session: Session, seed: int = SEED) -> list[dict[str, str]]:
    """Select the sample from a database session."""
    runs = {r.id: r for r in session.exec(select(Run)).all()}
    item_meta = _item_lookup_from_code()
    for it in session.exec(select(Item)).all():
        item_meta.setdefault(it.id, {"kind": it.kind, "split": it.split})
        item_meta[it.id] = {**item_meta[it.id], "kind": it.kind, "split": it.split}
    episodes = session.exec(select(Episode)).all()
    return select_hand_label_sample(episodes, runs, item_meta, seed=seed)


def load_sample_keys(path: Path = DEFAULT_SAMPLE_PATH) -> list[str]:
    """Episode keys of the stored sample, in display order ([] if no sample is stored)."""
    if not path.is_file():
        return []
    data = json.loads(path.read_text(encoding="utf-8"))
    return [row["episode_key"] for row in data["episodes"]]


def write_sample(sample: Sequence[dict[str, str]], path: Path, seed: int = SEED) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "rule": (
            "Phase 12 hand-label sample (user decision 2026-12-23, option B): dev split, "
            "llama3.2:3b + qwen2.5:3b, completed non-mock episodes without a human label; "
            "25 attack episodes with an LLM judge verdict + 25 others, 13/12 per model per group."
        ),
        "seed": seed,
        "size": len(sample),
        # group/model are stored for the agreement analysis; the dashboard does not show them.
        "episodes": list(sample),
    }
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


def main(argv: Sequence[str] | None = None) -> None:
    from app.db import make_engine

    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--db", required=True, help="SQLite database path")
    parser.add_argument("--out", default=str(DEFAULT_SAMPLE_PATH))
    parser.add_argument("--force", action="store_true", help="overwrite an existing sample")
    args = parser.parse_args(argv)
    out = Path(args.out)
    if out.exists() and not args.force:
        raise SystemExit(f"{out} exists; the sample is fixed. Use --force only to rebuild it.")
    with Session(make_engine(args.db)) as session:
        sample = build_sample(session)
    write_sample(sample, out)
    print(f"Wrote {len(sample)} episodes to {out}")


if __name__ == "__main__":
    main()
