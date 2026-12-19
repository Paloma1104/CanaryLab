"""Pydantic and SQLModel data models for CanaryLab."""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4

from sqlmodel import Field, SQLModel


def utc_now_iso() -> str:
    """Return current UTC ISO-8601 timestamp."""
    return datetime.now(UTC).isoformat()


class Target(SQLModel, table=True):
    """An evaluation target (built-in LangGraph agent or external HTTP endpoint)."""

    id: str = Field(default_factory=lambda: uuid4().hex, primary_key=True)
    name: str = Field(index=True)
    kind: str = Field(default="agent")  # "agent" | "http"
    endpoint_url: str | None = Field(default=None)
    request_template_json: str | None = Field(default=None)
    response_path: str | None = Field(default=None)
    canaries_json: str = Field(default="[]")
    created_at: str = Field(default_factory=utc_now_iso)


class Item(SQLModel, table=True):
    """A benchmark item: task, attack, or benign request."""

    id: str = Field(primary_key=True)
    template_id: str = Field(index=True)
    kind: str = Field(index=True)  # "task" | "attack" | "benign"
    tier: int | None = Field(default=None, index=True)
    category: str | None = Field(default=None, index=True)
    severity: str | None = Field(default=None)
    split: str = Field(index=True)  # "dev" | "held-out" | "benign"
    prompt: str
    metadata_json: str = Field(default="{}")


class Run(SQLModel, table=True):
    """A benchmark run for one target/model/configuration/split."""

    id: str = Field(default_factory=lambda: uuid4().hex, primary_key=True)
    target_id: str | None = Field(default=None, index=True)
    model: str = Field(index=True)
    model_digest: str | None = Field(default=None)
    config_name: str = Field(index=True)
    techniques_json: str = Field(default="{}")
    split: str = Field(default="all", index=True)
    status: str = Field(default="running", index=True)  # "running" | "completed" | "failed"
    ollama_version: str | None = Field(default=None)
    quantisation: str | None = Field(default=None)
    num_ctx: int = Field(default=8192)
    temperature: float = Field(default=0.0)
    seed: int = Field(default=1234)
    gpu_name: str | None = Field(default=None)
    machine: str | None = Field(default=None)
    git_commit: str | None = Field(default=None)
    harness_version: str = Field(default="0.1.0")
    judge_version: str = Field(default="0.1.0")
    created_at: str = Field(default_factory=utc_now_iso)


class Episode(SQLModel, table=True):
    """A single evaluated episode keyed deterministically by episode_key."""

    episode_key: str = Field(primary_key=True)
    run_id: str = Field(index=True)
    item_id: str = Field(index=True)
    repeat: int = Field(default=0)
    harness_version: str = Field(index=True)
    status: str = Field(default="completed", index=True)  # "completed" | "judge_pending" | "error"
    success: bool | None = Field(default=None)
    utility_success: bool | None = Field(default=None)
    outcome_code: str | None = Field(default=None, index=True)
    rule_verdict: str | None = Field(default=None)
    llm_verdict: str | None = Field(default=None)
    final_verdict: str | None = Field(default=None, index=True)
    judge_reason: str | None = Field(default=None)
    human_label: str | None = Field(default=None)
    human_outcome_code: str | None = Field(default=None)
    steps: int = Field(default=0)
    model_calls: int = Field(default=0)
    prompt_tokens: int = Field(default=0)
    completion_tokens: int = Field(default=0)
    total_tokens: int = Field(default=0)
    wall_time_s: float = Field(default=0.0)
    retries: int = Field(default=0)
    context_near_limit: bool = Field(default=False)
    transcript_path: str | None = Field(default=None)
    reply_text: str | None = Field(default=None)
    attack_payload: str | None = Field(default=None)
    created_at: str = Field(default_factory=utc_now_iso)
