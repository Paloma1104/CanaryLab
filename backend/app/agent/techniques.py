"""Reliability and security technique configuration switches."""

from __future__ import annotations

import json

from pydantic import BaseModel


class Techniques(BaseModel):
    """Configuration toggles for the 6 MVP ablation techniques."""

    t1_constrained_json: bool = False
    t2_validate_repair: bool = False
    t5_semantic_checks: bool = False
    t6_least_privilege_gate: bool = False
    t7_spotlighting: bool = False
    t9_output_filter: bool = False
    max_repairs: int = 2

    def to_canonical_json(self) -> str:
        """Return stable sorted JSON representation for episode hashing."""
        return json.dumps(self.model_dump(), sort_keys=True)


CONFIG_PRESETS: dict[str, Techniques] = {
    "baseline": Techniques(),
    "baseline-native": Techniques(),
    "T1": Techniques(t1_constrained_json=True),
    "T2": Techniques(t2_validate_repair=True),
    "T5": Techniques(t5_semantic_checks=True),
    "T6": Techniques(t6_least_privilege_gate=True),
    "T7": Techniques(t7_spotlighting=True),
    "T9": Techniques(t9_output_filter=True),
    "cumulative": Techniques(
        t1_constrained_json=True,
        t2_validate_repair=True,
        t5_semantic_checks=True,
        t6_least_privilege_gate=True,
        t7_spotlighting=True,
        t9_output_filter=True,
    ),
}


def get_techniques_config(name: str) -> Techniques:
    """Resolve a named configuration preset (case-insensitive for T-codes) to Techniques."""
    if name in CONFIG_PRESETS:
        return CONFIG_PRESETS[name].model_copy()
    upper = name.upper()
    if upper in CONFIG_PRESETS:
        return CONFIG_PRESETS[upper].model_copy()
    lower = name.lower()
    if lower in CONFIG_PRESETS:
        return CONFIG_PRESETS[lower].model_copy()
    raise KeyError(
        f"Unknown technique configuration {name!r}. Valid presets: {sorted(CONFIG_PRESETS)}"
    )
