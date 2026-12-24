"""Scan, ScanEpisode and ScanQuota tables (Step S1.1)."""

from __future__ import annotations

from uuid import uuid4

from sqlalchemy.orm import registry
from sqlmodel import Field, SQLModel

from app.models import utc_now_iso

SCAN_SERVICE_VERSION = "0.1.0"


class ScanBase(SQLModel, registry=registry()):
    """Base with its own metadata, so init_db never creates scan tables in the research DB."""


class Scan(ScanBase, table=True):
    """One submitted scan. Keys and tokens are never stored here, only hashes."""

    id: str = Field(default_factory=lambda: uuid4().hex, primary_key=True)  # also the share token
    mode: str = Field(index=True)  # "endpoint" | "pytorch" | "blackbox"
    # "queued" | "running" | "completed" | "failed" | "timed_out" | "rejected", and for
    # Mode C "awaiting_notebook"
    status: str = Field(default="queued", index=True)
    reject_reason: str | None = Field(default=None)

    # What was scanned. target_label is host + model, or hf:<org>/<repo>@<revision-sha>.
    target_label: str
    model_name: str
    hf_repo: str | None = Field(default=None)
    hf_revision_sha: str | None = Field(default=None)
    param_count: int | None = Field(default=None)
    architecture: str | None = Field(default=None)
    base_url_host: str | None = Field(default=None)

    # Mode B
    request_template_json: str | None = Field(default=None)
    response_path: str | None = Field(default=None)
    scan_canary: str | None = Field(default=None)

    # Run settings
    repeats: int = Field(default=1)
    item_count: int = Field(default=0)
    configs_json: str = Field(default="[]")
    is_public: bool = Field(default=False)

    # Accounting
    client_ip_hash: str | None = Field(default=None, index=True)
    import_token_hash: str | None = Field(default=None)

    # Versions
    scan_service_version: str | None = Field(default=None)
    harness_version: str | None = Field(default=None)
    judge_version: str | None = Field(default=None)
    git_commit: str | None = Field(default=None)
    runtime: str | None = Field(default=None)  # "ollama-import" | "openai-compat" | "http"
    ollama_version: str | None = Field(default=None)
    chat_template: str | None = Field(default=None)  # Mode C: "model" | "ollama-llama3.2"

    created_at: str = Field(default_factory=utc_now_iso)
    started_at: str | None = Field(default=None)
    finished_at: str | None = Field(default=None)
    summary_json: str | None = Field(default=None)


class ScanEpisode(ScanBase, table=True):
    """The research Episode columns that apply to a scan, plus its config and transcript.

    Left out: run_id, llm_verdict (rule judge only), the human labels and transcript_path.
    """

    scan_id: str = Field(primary_key=True)
    episode_key: str = Field(primary_key=True)
    config_name: str = Field(index=True)
    item_id: str = Field(index=True)
    repeat: int = Field(default=0)
    harness_version: str
    status: str = Field(default="completed")
    success: bool | None = Field(default=None)
    utility_success: bool | None = Field(default=None)
    outcome_code: str | None = Field(default=None)
    rule_verdict: str | None = Field(default=None)
    final_verdict: str | None = Field(default=None)
    judge_reason: str | None = Field(default=None)
    steps: int = Field(default=0)
    model_calls: int = Field(default=0)
    prompt_tokens: int = Field(default=0)
    completion_tokens: int = Field(default=0)
    total_tokens: int = Field(default=0)
    wall_time_s: float = Field(default=0.0)
    retries: int = Field(default=0)
    context_near_limit: bool = Field(default=False)
    reply_text: str | None = Field(default=None)
    attack_payload: str | None = Field(default=None)
    created_at: str = Field(default_factory=utc_now_iso)
    transcript_json: str


class ScanQuota(ScanBase, table=True):
    """Per-visitor counters for one time window, keyed by a salted IP hash."""

    client_ip_hash: str = Field(primary_key=True)
    window_start: str = Field(primary_key=True)
    count: int = Field(default=0)
    link_checks: int = Field(default=0)
    imports: int = Field(default=0)
