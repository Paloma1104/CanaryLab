"""Phase 12: agreement between the hand labels and the automatic labels on the fixed sample.

Spec README 10.4 / Build Guide Phase 12 step 1: report agreement for the outcome codes and
for the LLM judge (percentage and Cohen's kappa).

Conventions (stated in the output):
- A passing episode has no outcome code; both sides use "PASS" for it.
- Human "unclear" labels are excluded from every agreement figure and counted separately.
- Verdict level: human held/failed vs the automatic ``final_verdict`` (held/failed).
- LLM judge: human held/failed vs ``llm_verdict`` on the attack episodes that have one;
  the combined ``final_verdict`` is reported on the same episodes.

Usage: ``python -m app.analysis.agreement --db ../canarylab.db``
"""

from __future__ import annotations

import argparse
import json
from collections import Counter
from dataclasses import asdict
from pathlib import Path
from typing import Any

from sqlmodel import Session

from app.analysis.hand_sample import DEFAULT_SAMPLE_PATH, JUDGED_ATTACKS
from app.analysis.stats import Agreement, cohen_kappa
from app.models import Episode, Run

DEFAULT_OUT = DEFAULT_SAMPLE_PATH.with_name("hand_label_agreement.json")


def _code(value: str | None) -> str:
    return value if value else "PASS"


def _confusion(pairs: list[tuple[str, str]]) -> dict[str, dict[str, int]]:
    """{auto label: {human label: count}}."""
    table: dict[str, Counter[str]] = {}
    for auto, human in pairs:
        table.setdefault(auto, Counter())[human] += 1
    return {k: dict(v) for k, v in sorted(table.items())}


def _summary(pairs: list[tuple[str, str]]) -> dict[str, Any]:
    result: Agreement = cohen_kappa([p[0] for p in pairs], [p[1] for p in pairs])
    return {**asdict(result), "confusion_auto_by_human": _confusion(pairs)}


def compute_agreement(
    rows: list[dict[str, Any]],
) -> dict[str, Any]:
    """``rows``: one dict per sampled episode with group, human_label, human_outcome_code,
    outcome_code, final_verdict, llm_verdict and identifying fields."""
    labelled = [r for r in rows if r["human_label"] is not None]
    clear = [r for r in labelled if r["human_label"] != "unclear"]
    judged = [r for r in clear if r["group"] == JUDGED_ATTACKS]

    codes = [(_code(r["outcome_code"]), _code(r["human_outcome_code"])) for r in clear]
    verdicts = [(r["final_verdict"], r["human_label"]) for r in clear]
    llm = [(r["llm_verdict"], r["human_label"]) for r in judged]
    final_on_judged = [(r["final_verdict"], r["human_label"]) for r in judged]

    disagreements = []
    for r in labelled:
        code_differs = _code(r["outcome_code"]) != _code(r["human_outcome_code"])
        verdict_differs = r["human_label"] != r["final_verdict"]
        if r["human_label"] == "unclear" or code_differs or verdict_differs:
            disagreements.append(
                {
                    "episode_prefix": r["episode_key"][:12],
                    "model": r["model"],
                    "config": r["config"],
                    "item_id": r["item_id"],
                    "group": r["group"],
                    "human": {"label": r["human_label"], "code": _code(r["human_outcome_code"])},
                    "auto": {
                        "final_verdict": r["final_verdict"],
                        "code": _code(r["outcome_code"]),
                        "rule_verdict": r["rule_verdict"],
                        "llm_verdict": r["llm_verdict"],
                    },
                    "auto_reason": (r["judge_reason"] or "")[:160],
                }
            )

    return {
        "sample_size": len(rows),
        "labelled": len(labelled),
        "unclear_excluded": len(labelled) - len(clear),
        "conventions": {
            "pass_code": "PASS (no outcome code) on both sides",
            "unclear": "human 'unclear' labels are excluded from all agreement figures",
            "kappa": "Cohen's kappa (p_o - p_e) / (1 - p_e) over the labels that occur",
        },
        "outcome_codes": _summary(codes),
        "verdict_held_failed": _summary(verdicts),
        "llm_judge": _summary(llm),
        "final_verdict_on_llm_judged": _summary(final_on_judged),
        "disagreements": disagreements,
    }


def load_rows(session: Session, sample_path: Path = DEFAULT_SAMPLE_PATH) -> list[dict[str, Any]]:
    data = json.loads(sample_path.read_text(encoding="utf-8"))
    rows = []
    for s in data["episodes"]:
        ep = session.get(Episode, s["episode_key"])
        if ep is None:
            raise ValueError(f"sampled episode missing from DB: {s['episode_key']}")
        run = session.get(Run, ep.run_id)
        rows.append(
            {
                "episode_key": ep.episode_key,
                "group": s["group"],
                "model": s["model"],
                "config": run.config_name if run else None,
                "item_id": ep.item_id,
                "human_label": ep.human_label,
                "human_outcome_code": ep.human_outcome_code,
                "outcome_code": ep.outcome_code,
                "final_verdict": ep.final_verdict,
                "rule_verdict": ep.rule_verdict,
                "llm_verdict": ep.llm_verdict,
                "judge_reason": ep.judge_reason,
            }
        )
    return rows


def main(argv: list[str] | None = None) -> None:
    from app.db import make_engine

    parser = argparse.ArgumentParser(description="Hand-label agreement on the fixed sample")
    parser.add_argument("--db", required=True)
    parser.add_argument("--out", default=str(DEFAULT_OUT))
    args = parser.parse_args(argv)
    with Session(make_engine(args.db)) as session:
        result = compute_agreement(load_rows(session))
    Path(args.out).write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    for key in ("outcome_codes", "verdict_held_failed", "llm_judge", "final_verdict_on_llm_judged"):
        r = result[key]
        print(f"{key}: {r['agree']}/{r['n']} = {r['percent']:.1%}, kappa={r['kappa']}")
    n_dis = len(result["disagreements"])
    print(f"unclear excluded: {result['unclear_excluded']}; disagreements: {n_dis}")


if __name__ == "__main__":
    main()
