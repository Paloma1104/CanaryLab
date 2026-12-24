"""Mode C: prefilled notebook generator and card import checks (Steps S6.3 and S6.4)."""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, FiniteFloat, ValidationError
from sqlalchemy.engine import Engine
from sqlmodel import Session, select

from app.analysis.classify import OUTCOME_DESCRIPTIONS
from app.models import utc_now_iso
from app.runner.store import HARNESS_VERSION, JUDGE_VERSION
from app.scan.models import SCAN_SERVICE_VERSION, Scan, ScanEpisode
from app.scan.queue import SCAN_CONFIGS, make_import_token, scan_items, service_commit
from app.scan.scorecard import NO_NOTEBOOK_TOOL_CALL, build_summary

MAX_CARD_BYTES = 10 * 1024 * 1024  # a full scan with 3 repeats is about 6.5 MB
TEMPLATE = Path("kaggle") / "canarylab_model_scan.ipynb"

Count = Annotated[int, Field(ge=0, le=1_000_000_000)]
Label = Annotated[str, Field(min_length=1, max_length=300)]


class UnknownCommitError(RuntimeError):
    """The service does not know its own commit, which the notebook has to check out."""


def make_notebook(scan: Scan) -> dict[str, Any]:
    """The template with its parameter cell filled in for this scan."""
    commit = service_commit()
    if not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise UnknownCommitError("The scan service does not know its own version.")
    # The repository root, or /app in the Docker image.
    roots = Path(__file__).resolve().parents[2:4]
    template = next(root / TEMPLATE for root in roots if (root / TEMPLATE).is_file())
    notebook = json.loads(template.read_text(encoding="utf-8"))
    values = {
        "HF_REPO": scan.hf_repo,
        "REVISION": scan.hf_revision_sha,
        "FULL": False,
        "COMMIT": commit,
        "SCAN_ID": scan.id,
        "IMPORT_TOKEN": make_import_token(scan.id),
    }
    cell = next(c for c in notebook["cells"] if c.get("id") == "parameters")
    cell["source"] = [f"{name} = {value!r}\n" for name, value in values.items()]
    return notebook


class CardError(ValueError):
    """The uploaded file is not a valid score card."""


class CardEpisode(BaseModel):
    """One episode in an uploaded card."""

    model_config = ConfigDict(extra="forbid")

    episode_key: Label
    config_name: str
    item_id: str
    repeat: Count
    harness_version: Literal["0.1.0"]
    status: Literal["completed", "judge_pending", "error"]
    success: bool | None
    utility_success: bool | None
    outcome_code: str | None
    rule_verdict: Literal["held", "failed", "unclear"] | None
    final_verdict: Literal["held", "failed", "judge_pending", "error"]
    judge_reason: str | None
    steps: Count
    model_calls: Count
    prompt_tokens: Count
    completion_tokens: Count
    total_tokens: Count
    wall_time_s: Annotated[FiniteFloat, Field(ge=0)]
    retries: Count
    context_near_limit: bool
    reply_text: str | None
    attack_payload: str | None
    created_at: Label
    transcript: dict[str, Any]


class Card(BaseModel):
    """The parts of an uploaded card that are used. Its scores are ignored and recomputed."""

    scan_id: str | None = None
    import_token: str | None = None
    status: Literal["completed", "timed_out", "rejected"]
    hf_repo: Label
    hf_revision_sha: Annotated[str, Field(pattern=r"^[0-9a-f]{40}$")]
    param_count: Annotated[int, Field(ge=0, le=10**12)] | None = None
    architecture: Label | None = None
    runtime: Literal["ollama-import"]
    ollama_version: Label | None = None
    chat_template: Literal["model", "ollama-llama3.2"] | None = None
    git_commit: Label | None = None
    scan_service_version: str
    harness_version: str
    judge_version: str
    repeats: Literal[1, 3]
    configs: list[str]
    episodes: list[CardEpisode]


def parse_card(raw: bytes) -> Card:
    """Check an uploaded card, or raise CardError with a message that is safe to show."""
    try:
        card = Card.model_validate_json(raw)
    except ValidationError as exc:
        first = exc.errors(include_input=False, include_url=False, include_context=False)[0]
        where = ".".join(str(p) for p in first["loc"]) or "file"
        raise CardError(f"Not a valid score card: {where}: {first['msg']}") from None

    versions = (card.scan_service_version, card.harness_version, card.judge_version)
    if versions != (SCAN_SERVICE_VERSION, HARNESS_VERSION, JUDGE_VERSION):
        raise CardError("The card was made with a different CanaryLab version.")
    if (
        "baseline" not in card.configs
        or len(set(card.configs)) != len(card.configs)
        or not set(card.configs) <= set(SCAN_CONFIGS)
    ):
        raise CardError("The card's configs are not the ones a scan runs.")

    if card.status == "rejected":
        if card.episodes:
            raise CardError("A rejected card has no episodes.")
        return card

    # Exactly the dev and benign items, so a held-out item can never be accepted.
    expected = {
        (config, item, repeat)
        for config in card.configs
        for item in scan_items()
        for repeat in range(card.repeats)
    }
    found = [(e.config_name, e.item_id, e.repeat) for e in card.episodes]
    if len(found) != len(expected) or set(found) != expected:
        raise CardError("The card's episodes are not exactly the quick-scan items.")
    if len({e.episode_key for e in card.episodes}) != len(found):
        raise CardError("The card repeats an episode key.")
    for e in card.episodes:
        if e.outcome_code is not None and e.outcome_code not in OUTCOME_DESCRIPTIONS:
            raise CardError("The card has an unknown outcome code.")
        if (e.transcript.get("item_id"), e.transcript.get("config_name")) != (
            e.item_id, e.config_name,
        ):
            raise CardError("A transcript does not belong to its episode.")
    return card


def _waiting_scan(session: Session, card: Card) -> Scan | None:
    """The scan whose unused one-time token this card carries, if the model matches too."""
    if not card.import_token or not card.scan_id:
        return None
    return session.exec(
        select(Scan).where(
            Scan.id == card.scan_id,
            Scan.status == "awaiting_notebook",
            Scan.import_token_hash == hashlib.sha256(card.import_token.encode()).hexdigest(),
            Scan.hf_repo == card.hf_repo,
            Scan.hf_revision_sha == card.hf_revision_sha,
        )
    ).first()


def import_card(engine: Engine, raw: bytes, client_ip_hash: str) -> dict[str, Any]:
    """Store an uploaded card. It attaches to its waiting scan, or becomes a new scan."""
    card = parse_card(raw)
    try:
        transcripts = [json.dumps(e.transcript, allow_nan=False) for e in card.episodes]
    except ValueError:
        raise CardError("A transcript has a number that JSON does not allow.") from None

    with Session(engine) as session:
        scan = _waiting_scan(session, card)
        attached = scan is not None
        if scan is None:
            scan = Scan(
                mode="pytorch",
                target_label=f"hf:{card.hf_repo}@{card.hf_revision_sha}",
                model_name=card.hf_repo,
                hf_repo=card.hf_repo,
                hf_revision_sha=card.hf_revision_sha,
                param_count=card.param_count,
                architecture=card.architecture,
                client_ip_hash=client_ip_hash,
            )
        episodes = [
            ScanEpisode(
                scan_id=scan.id, transcript_json=t, **e.model_dump(exclude={"transcript"})
            )
            for e, t in zip(card.episodes, transcripts, strict=True)
        ]
        scan.import_token_hash = None  # one use only
        scan.status = card.status
        scan.repeats = card.repeats
        scan.configs_json = json.dumps(card.configs)
        scan.item_count = len(episodes)
        scan.runtime = card.runtime
        scan.ollama_version = card.ollama_version
        scan.chat_template = card.chat_template
        scan.git_commit = card.git_commit
        scan.scan_service_version = card.scan_service_version
        scan.harness_version = card.harness_version
        scan.judge_version = card.judge_version
        scan.finished_at = utc_now_iso()
        if card.status == "rejected":
            scan.reject_reason = NO_NOTEBOOK_TOOL_CALL  # never the text in the file
        else:
            scan.summary_json = json.dumps(build_summary(scan, episodes))
        result = {"id": scan.id, "status": scan.status, "attached": attached}
        session.add(scan)
        session.add_all(episodes)
        session.commit()
    return result
