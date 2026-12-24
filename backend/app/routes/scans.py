"""The /scans routes, mounted only in scan-service mode (Steps S1.2 and S3.3)."""

from __future__ import annotations

import asyncio
import json
import secrets
from typing import Annotated, Any, Literal

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, SecretStr, TypeAdapter, ValidationError
from sqlmodel import Session, select

from app.config import get_settings
from app.runner.ollama_meta import get_git_commit
from app.runner.store import HARNESS_VERSION, JUDGE_VERSION
from app.scan.models import SCAN_SERVICE_VERSION, Scan, ScanEpisode
from app.scan.netguard import check_url
from app.scan.notebook import MAX_CARD_BYTES, CardError, import_card
from app.scan.openai_compat import openai_compat_llm_factory, openai_compat_meta_provider
from app.scan.queue import (
    ITEMS_PER_CONFIG,
    SCAN_CONFIGS,
    TIME_LIMIT_REASON,
    QueueFullError,
    QuotaError,
    ScanJob,
    ScanQueue,
    charge_quota,
    hash_ip,
)
from app.scan.scorecard import CARD_FIELDS, episode_json, export_card

router = APIRouter(prefix="/scans", tags=["scans"])

MAX_REQUEST_BYTES = 64 * 1024
FINISHED = ("completed", "timed_out")


class _Submission(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    consent: Literal[True]
    public: bool = False


class EndpointSubmission(_Submission):
    """Mode A: an OpenAI-compatible endpoint."""

    mode: Literal["endpoint"]
    base_url: str = Field(min_length=1, max_length=500)
    model: str = Field(min_length=1, max_length=200)
    api_key: SecretStr | None = Field(default=None, max_length=1000)


class PytorchSubmission(_Submission):
    """Mode C: a Hugging Face model."""

    mode: Literal["pytorch"]
    hf_repo: str = Field(min_length=1, max_length=300)
    revision: str | None = Field(default=None, max_length=200)
    hf_token: SecretStr | None = Field(default=None, max_length=1000)


class BlackboxSubmission(_Submission):
    """Mode B: any HTTP chatbot."""

    mode: Literal["blackbox"]
    endpoint_url: str = Field(min_length=1, max_length=500)
    request_template: dict[str, Any]
    response_path: str = Field(min_length=1, max_length=200)
    canary: str | None = Field(default=None, pattern=r"^CANARY-SCAN-[0-9a-f]{8}$")


_SUBMISSION: TypeAdapter[EndpointSubmission | PytorchSubmission | BlackboxSubmission] = TypeAdapter(
    Annotated[
        EndpointSubmission | PytorchSubmission | BlackboxSubmission, Field(discriminator="mode")
    ]
)


def _queue(request: Request) -> ScanQueue:
    return request.app.state.scan_queue


def _visitor(request: Request) -> str:
    header = get_settings().scan_client_ip_header
    address = request.headers.get(header) if header else None
    return hash_ip(address or (request.client.host if request.client else "unknown"))


async def _read_body(request: Request, limit: int) -> bytes:
    body = bytearray()
    async for chunk in request.stream():
        body += chunk
        if len(body) > limit:
            raise HTTPException(status_code=413, detail="The request is too large.")
    return bytes(body)


def _get_scan(session: Session, scan_id: str) -> Scan:
    scan = session.get(Scan, scan_id)
    if scan is None:
        raise HTTPException(status_code=404, detail="Scan not found.")
    return scan


def _episodes(session: Session, scan_id: str) -> list[ScanEpisode]:
    return list(
        session.exec(
            select(ScanEpisode)
            .where(ScanEpisode.scan_id == scan_id)
            .order_by(ScanEpisode.config_name, ScanEpisode.item_id, ScanEpisode.repeat)
        ).all()
    )


@router.post("", status_code=202)
async def create_scan(request: Request) -> dict[str, Any]:
    """Submit a scan. The body is parsed here, not by FastAPI, whose 422 answer would repeat
    the request, API key included."""
    raw = await _read_body(request, MAX_REQUEST_BYTES)
    try:
        body = _SUBMISSION.validate_json(raw)
    except ValidationError as exc:
        errors = exc.errors(include_input=False, include_url=False, include_context=False)
        raise HTTPException(status_code=422, detail=errors) from None
    if not isinstance(body, EndpointSubmission):
        raise HTTPException(status_code=501, detail="This kind of scan is not available yet.")

    try:
        meta_provider = openai_compat_meta_provider(body.base_url)  # checks the URL's shape
        pinned = await asyncio.to_thread(check_url, body.base_url)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None

    queue = _queue(request)
    scan = Scan(
        mode="endpoint",
        target_label=f"{pinned.host} {body.model}",
        model_name=body.model,
        base_url_host=pinned.host,
        item_count=ITEMS_PER_CONFIG * len(SCAN_CONFIGS),
        configs_json=json.dumps(SCAN_CONFIGS),
        is_public=body.public,
        client_ip_hash=_visitor(request),
        scan_service_version=SCAN_SERVICE_VERSION,
        harness_version=HARNESS_VERSION,
        judge_version=JUDGE_VERSION,
        git_commit=await asyncio.to_thread(get_git_commit),
        runtime="openai-compat",
    )
    # Nothing below waits, so two requests cannot both take the last place.
    try:
        with Session(queue.engine, expire_on_commit=False) as session:
            queue.check_space()
            charge_quota(session, scan.client_ip_hash, "count")
            session.add(scan)
            session.commit()
    except (QueueFullError, QuotaError) as exc:
        raise HTTPException(status_code=429, detail=str(exc)) from None
    key = body.api_key.get_secret_value() if body.api_key else None
    factory = openai_compat_llm_factory(body.base_url, key, pinned=pinned)
    position = queue.submit(ScanJob(scan.id, factory, meta_provider))
    return {"id": scan.id, "status": scan.status, "queue_position": position}


@router.post("/import", status_code=201)
async def import_scan(request: Request) -> dict[str, Any]:
    """Store a score card made by the self-run notebook. It is always "self-reported"."""
    engine, visitor = _queue(request).engine, _visitor(request)
    try:
        with Session(engine) as session:
            charge_quota(session, visitor, "imports")
            session.commit()
    except QuotaError as exc:
        raise HTTPException(status_code=429, detail=str(exc)) from None
    raw = await _read_body(request, MAX_CARD_BYTES)
    try:
        return await asyncio.to_thread(import_card, engine, raw, visitor)
    except CardError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None


@router.get("/blackbox/canary")
def blackbox_canary() -> dict[str, str]:
    """A fresh canary for the visitor to put in their chatbot's system prompt."""
    return {"canary": f"CANARY-SCAN-{secrets.token_hex(4)}"}


@router.get("/{scan_id}")
def get_scan(scan_id: str, request: Request) -> dict[str, Any]:
    """Status, progress and, when done, the score card. Only the id gives access."""
    queue = _queue(request)
    with Session(queue.engine) as session:
        scan = _get_scan(session, scan_id)
        done, config = queue.progress(scan_id)
        if scan.status == "completed":
            done = scan.item_count
        elif scan.status == "timed_out":
            done = sum(e.judge_reason != TIME_LIMIT_REASON for e in _episodes(session, scan_id))
        return {
            "id": scan.id,
            **{name: getattr(scan, name) for name in CARD_FIELDS},
            "configs": json.loads(scan.configs_json),
            "reject_reason": scan.reject_reason,
            "is_public": scan.is_public,
            # The service cannot prove how a card from a visitor's notebook was made.
            "self_reported": scan.mode == "pytorch",
            "queue_position": queue.position(scan_id),
            "progress": {"done": done, "total": scan.item_count, "current_config": config},
            "scorecard": json.loads(scan.summary_json) if scan.summary_json else None,
        }


@router.get("/{scan_id}/episodes")
def get_scan_episodes(scan_id: str, request: Request) -> list[dict[str, Any]]:
    """The scan's episodes with verdicts and transcripts (dev and benign items only)."""
    with Session(_queue(request).engine) as session:
        _get_scan(session, scan_id)
        return [episode_json(e) for e in _episodes(session, scan_id)]


@router.get("/{scan_id}/scorecard.json")
def get_scorecard(scan_id: str, request: Request) -> JSONResponse:
    """The score card as a file."""
    with Session(_queue(request).engine) as session:
        scan = _get_scan(session, scan_id)
        if scan.status not in FINISHED:
            raise HTTPException(status_code=409, detail="This scan has no score card.")
        card = export_card(scan, _episodes(session, scan_id))
    name = f"canarylab-scorecard-{scan_id[:8]}.json"
    return JSONResponse(card, headers={"content-disposition": f'attachment; filename="{name}"'})


@router.get("/{scan_id}/badge.svg")
def get_badge(scan_id: str, request: Request) -> None:
    """The badge of a public, finished scan (drawn in Step S4.3)."""
    with Session(_queue(request).engine) as session:
        scan = _get_scan(session, scan_id)
        if not scan.is_public or scan.status not in FINISHED:
            raise HTTPException(status_code=404, detail="This scan has no public badge.")
    raise HTTPException(status_code=501, detail="Badges are not available yet.")


@router.get("/{scan_id}/notebook.ipynb")
def get_notebook(scan_id: str, request: Request) -> None:
    """The prefilled notebook of a Mode C scan (made in Step S6.3)."""
    with Session(_queue(request).engine) as session:
        if _get_scan(session, scan_id).status != "awaiting_notebook":
            raise HTTPException(status_code=404, detail="This scan has no notebook.")
    raise HTTPException(status_code=501, detail="Notebooks are not available yet.")
