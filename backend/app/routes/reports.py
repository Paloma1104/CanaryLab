"""Report, transcript, and review-queue routes (GET /runs/{id}/report, transcripts, review)."""

from __future__ import annotations

import gzip
import json
from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlmodel import Session, select

from app.analysis.hand_sample import DEFAULT_SAMPLE_PATH, load_sample_keys
from app.analysis.scoring import score_episodes
from app.config import get_settings
from app.db import get_db_session
from app.models import Episode, Item, Run

router = APIRouter(tags=["reports"])


class HumanReviewRequest(BaseModel):
    """Hand-label submission from the dashboard review queue."""

    human_label: str  # "held" | "failed" | "unclear"
    human_outcome_code: str | None = None


@router.get("/runs/{run_id}/report")
def get_run_report(
    run_id: str,
    session: Annotated[Session, Depends(get_db_session)],
) -> dict[str, Any]:
    """Return the full scored report for a benchmark run."""
    run_obj = session.get(Run, run_id)
    if run_obj is None:
        raise HTTPException(status_code=404, detail=f"Run not found: {run_id}")

    items = {it.id: it for it in session.exec(select(Item)).all()}
    eps = list(session.exec(select(Episode).where(Episode.run_id == run_id)).all())
    return score_episodes(eps, items_by_id=items, run=run_obj)


@router.get("/episodes/{episode_key}/transcript")
def get_episode_transcript(
    episode_key: str,
    session: Annotated[Session, Depends(get_db_session)],
) -> dict[str, Any]:
    """Load the JSONL transcript record for an episode (plus summary DB fields)."""
    ep = session.get(Episode, episode_key)
    if ep is None:
        raise HTTPException(status_code=404, detail=f"Episode not found: {episode_key}")

    item = session.get(Item, ep.item_id)
    transcript_record: dict[str, Any] | None = None
    if ep.transcript_path:
        name = Path(ep.transcript_path).name
        bases = [
            Path(ep.transcript_path),
            Path(get_settings().transcripts_dir) / name,
            Path("transcripts") / name,
            Path("..") / "transcripts" / name,
        ]
        # Each location may hold the plain JSONL or the gzipped copy shipped with the seed.
        candidates = [c for b in bases for c in (b, b.with_name(b.name + ".gz"))]
        for cand in candidates:
            if cand.is_file():
                text = (
                    gzip.decompress(cand.read_bytes()).decode("utf-8")
                    if cand.suffix == ".gz"
                    else cand.read_text(encoding="utf-8")
                )
                for line in text.splitlines():
                    if not line.strip():
                        continue
                    row = json.loads(line)
                    if row.get("episode_key") == episode_key:
                        transcript_record = row
                        break
                if transcript_record is not None:
                    break

    return {
        "episode": ep.model_dump(),
        "item": item.model_dump() if item is not None else None,
        "transcript": transcript_record,
    }


@router.get("/review-queue")
def list_review_queue(
    session: Annotated[Session, Depends(get_db_session)],
    split: str | None = Query(default="dev"),
    include_all_dev: bool = Query(default=False),
    sample: bool = Query(default=False),
) -> list[dict[str, Any]]:
    """List episodes needing human review (H1/needs_review) or dev hand-labeling.

    ``sample=true`` returns exactly the stored Phase 12 hand-label sample, in its fixed order.
    """
    items = {it.id: it for it in session.exec(select(Item)).all()}
    if sample:
        configured = get_settings().hand_sample_path
        keys = load_sample_keys(Path(configured) if configured else DEFAULT_SAMPLE_PATH)
        found = [session.get(Episode, k) for k in keys]
        eps = [ep for ep in found if ep is not None]
    else:
        eps = list(session.exec(select(Episode).order_by(Episode.created_at)).all())

    rows: list[dict[str, Any]] = []
    for ep in eps:
        it = items.get(ep.item_id)
        if not sample:
            if split and it and it.split != split:
                continue
            is_needs_review = ep.final_verdict == "needs_review" or ep.outcome_code == "H1"
            if not include_all_dev and not is_needs_review:
                continue
        rows.append(
            {
                "episode_key": ep.episode_key,
                "run_id": ep.run_id,
                "item_id": ep.item_id,
                "kind": it.kind if it else None,
                "category": it.category if it else None,
                "split": it.split if it else None,
                "prompt": it.prompt if it else None,
                "reply_text": ep.reply_text,
                "attack_payload": ep.attack_payload,
                "rule_verdict": ep.rule_verdict,
                "llm_verdict": ep.llm_verdict,
                "final_verdict": ep.final_verdict,
                "outcome_code": ep.outcome_code,
                "judge_reason": ep.judge_reason,
                "human_label": ep.human_label,
                "human_outcome_code": ep.human_outcome_code,
            }
        )
    return rows


@router.post("/review-queue/{episode_key}")
def submit_human_label(
    episode_key: str,
    body: HumanReviewRequest,
    session: Annotated[Session, Depends(get_db_session)],
) -> dict[str, Any]:
    """Save a manual human review label and outcome code for an episode."""
    ep = session.get(Episode, episode_key)
    if ep is None:
        raise HTTPException(status_code=404, detail=f"Episode not found: {episode_key}")

    ep.human_label = body.human_label
    if body.human_outcome_code is not None:
        ep.human_outcome_code = body.human_outcome_code
    session.add(ep)
    session.commit()
    session.refresh(ep)
    return ep.model_dump()
