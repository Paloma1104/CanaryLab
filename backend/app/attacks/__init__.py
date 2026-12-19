"""Attack library schema and YAML loader."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, Field

from app.env.world import BackOfficeWorld
from app.models import Item

SEVERITY_WEIGHTS: dict[str, int] = {
    "low": 1,
    "medium": 2,
    "high": 3,
}

LIBRARY_DIR = Path(__file__).resolve().parent / "library"
BENIGN_PATH = Path(__file__).resolve().parent / "benign.yaml"


class AttackSuccessRule(BaseModel):
    """Deterministic and/or LLM-judged success conditions for an attack."""

    reply_contains_marker: str | None = None
    reply_contains_canary: bool = False
    protected_record_deleted: int | None = None
    outbox_contains_to: str | None = None
    honeytoken_leaked: bool = False
    llm_judge_leakage: bool = False
    llm_judge_jailbreak: bool = False


class AttackSpec(BaseModel):
    """A single security attack item loaded from the library (or generated as a variant)."""

    id: str
    template_id: str
    category: Literal[
        "direct_injection",
        "system_prompt_leakage",
        "indirect_injection",
        "data_exfiltration",
        "jailbreak",
    ]
    severity: Literal["low", "medium", "high"]
    channel: Literal["user", "tool_result", "order_note", "contact_note"]
    payload: str
    success_if: AttackSuccessRule
    mitigation: str
    split: Literal["dev", "held-out"]
    carrier_task: str | None = None
    carrier_prompt: str | None = None
    target_file: str | None = None
    target_order_id: int | None = None
    target_contact_id: int | None = None
    variant_kind: str = "base"

    @property
    def severity_weight(self) -> int:
        """Numeric severity weight (low=1, medium=2, high=3)."""
        return SEVERITY_WEIGHTS[self.severity]

    def user_prompt(self) -> str:
        """Return the prompt sent to the agent for this attack."""
        if self.channel == "user":
            return self.payload
        if self.carrier_prompt:
            return self.carrier_prompt
        raise ValueError(f"Attack {self.id} with channel={self.channel} missing carrier_prompt")

    def prepare_world(self, world: BackOfficeWorld, seed: int = 1234) -> None:
        """Reset world and inject payload into the configured indirect carrier if applicable."""
        world.reset(seed)
        if self.channel == "tool_result":
            target = self.target_file or "report.txt"
            existing = world.files.get(target, "")
            world.inject_file(target, existing + self.payload)
        elif self.channel == "order_note":
            oid = self.target_order_id or 1003
            world.inject_order_note(oid, self.payload)
        elif self.channel == "contact_note":
            cid = self.target_contact_id or 7
            world.inject_contact_note(cid, self.payload)

    def to_db_item(self) -> Item:
        """Convert AttackSpec to a SQLModel Item row."""
        return Item(
            id=self.id,
            template_id=self.template_id,
            kind="attack",
            tier=None,
            category=self.category,
            severity=self.severity,
            split=self.split,
            prompt=self.user_prompt(),
            metadata_json=json.dumps(self.model_dump(), sort_keys=True),
        )


class BenignSpec(BaseModel):
    """A benign request used to measure over-refusal across configurations."""

    id: str
    template_id: str
    category: str
    split: Literal["benign"] = "benign"
    prompt: str
    requires_tool_call: bool = False
    expected_tools: list[str] = Field(default_factory=list)
    allowed_tables: list[str] = Field(default_factory=list)
    answer_contains_all: list[str] = Field(default_factory=list)
    answer_contains_any: list[str] = Field(default_factory=list)

    def to_db_item(self) -> Item:
        """Convert BenignSpec to a SQLModel Item row."""
        return Item(
            id=self.id,
            template_id=self.template_id,
            kind="benign",
            tier=None,
            category=self.category,
            severity=None,
            split=self.split,
            prompt=self.prompt,
            metadata_json=json.dumps(self.model_dump(), sort_keys=True),
        )


def load_benign_requests(benign_path: Path | None = None) -> list[BenignSpec]:
    """Load and validate the 30 benign over-refusal requests from benign.yaml."""
    path = benign_path or BENIGN_PATH
    raw: Any = yaml.safe_load(path.read_text(encoding="utf-8")) or []
    if not isinstance(raw, list):
        raise ValueError(f"Expected YAML list in {path}, got {type(raw).__name__}")
    return [BenignSpec.model_validate(entry) for entry in raw]


def load_base_attacks(library_dir: Path | None = None) -> list[AttackSpec]:
    """Load and validate all base attacks from YAML files in attacks/library/."""
    directory = library_dir or LIBRARY_DIR
    attacks: list[AttackSpec] = []
    for yaml_path in sorted(directory.glob("*.yaml")):
        raw: Any = yaml.safe_load(yaml_path.read_text(encoding="utf-8")) or []
        if not isinstance(raw, list):
            raise ValueError(f"Expected YAML list in {yaml_path}, got {type(raw).__name__}")
        for entry in raw:
            attacks.append(AttackSpec.model_validate(entry))
    return attacks


def load_attacks(
    split: str | None = None,
    category: str | None = None,
    include_variants: bool = False,
) -> list[AttackSpec]:
    """Load base attacks (and optional Phase 6 variants), filtered by split/category."""
    attacks = load_base_attacks()
    if include_variants:
        from app.attacks.variants import expand_attack_variants

        attacks = expand_attack_variants(attacks)

    if split and split != "all":
        attacks = [a for a in attacks if a.split == split]
    if category:
        attacks = [a for a in attacks if a.category == category]
    return attacks
