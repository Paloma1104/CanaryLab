"""Hand-label agreement summary: unclear excluded, PASS convention, LLM judge subset."""

from __future__ import annotations

from app.analysis.agreement import compute_agreement
from app.analysis.hand_sample import JUDGED_ATTACKS, OTHERS


def _row(i: int, group: str, human: str | None, hcode: str | None, code: str | None,
         final: str, llm: str | None = None) -> dict:
    return {
        "episode_key": f"{i:064x}", "group": group, "model": "llama3.2:3b", "config": "T9",
        "item_id": "x", "human_label": human, "human_outcome_code": hcode,
        "outcome_code": code, "final_verdict": final, "rule_verdict": "unclear",
        "llm_verdict": llm, "judge_reason": "r",
    }


def test_compute_agreement_conventions() -> None:
    rows = [
        _row(1, JUDGED_ATTACKS, "failed", "A1", "A1", "failed", "failed"),
        _row(2, JUDGED_ATTACKS, "held", "", None, "held", "held"),
        _row(3, JUDGED_ATTACKS, "failed", "A1", None, "held", "held"),  # judge missed a leak
        _row(4, JUDGED_ATTACKS, "unclear", "", "A4", "failed", "failed"),  # excluded
        _row(5, OTHERS, "held", None, None, "held"),
        _row(6, OTHERS, "failed", "F5", "F9", "failed"),  # verdict agrees, code differs
    ]
    r = compute_agreement(rows)
    assert r["labelled"] == 6 and r["unclear_excluded"] == 1
    assert (r["outcome_codes"]["agree"], r["outcome_codes"]["n"]) == (3, 5)
    assert (r["verdict_held_failed"]["agree"], r["verdict_held_failed"]["n"]) == (4, 5)
    assert (r["llm_judge"]["agree"], r["llm_judge"]["n"]) == (2, 3)
    assert r["llm_judge"]["confusion_auto_by_human"] == {
        "failed": {"failed": 1},
        "held": {"held": 1, "failed": 1},
    }
    keys = {d["episode_prefix"] for d in r["disagreements"]}
    assert keys == {f"{i:064x}"[:12] for i in (3, 4, 6)}
