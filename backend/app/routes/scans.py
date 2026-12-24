"""The /scans routes, mounted only in scan-service mode (Steps S1.2 and S3.3)."""

from __future__ import annotations

import asyncio
import hashlib
import json
import secrets
from collections.abc import Callable
from typing import Annotated, Any, Literal

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, ConfigDict, Field, SecretStr, TypeAdapter, ValidationError
from sqlmodel import Session, select

from app.config import get_settings
from app.scan.blackbox import BlackboxTarget, check_template, new_scan
from app.scan.hf_model import (
    HfModelError,
    HubUnavailableError,
    check_repo,
    check_revision,
    parse_link,
)
from app.scan.models import Scan, ScanEpisode
from app.scan.netguard import check_url
from app.scan.notebook import (
    MAX_CARD_BYTES,
    CardError,
    UnknownCommitError,
    import_card,
    make_notebook,
)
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
    make_import_token,
    version_fields,
)
from app.scan.scorecard import CARD_FIELDS, episode_json, export_card, render_badge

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
    if isinstance(body, PytorchSubmission):
        return await _create_notebook_scan(request, body)
    try:
        if isinstance(body, EndpointSubmission):
            return await _create_endpoint_scan(request, body)
        return await _create_blackbox_scan(request, body)
    except (QueueFullError, QuotaError) as exc:
        raise HTTPException(status_code=429, detail=str(exc)) from None
    except ValueError as exc:  # the address or the template
        raise HTTPException(status_code=422, detail=str(exc)) from None


def _submit(queue: ScanQueue, scan: Scan, make_job: Callable[[], ScanJob]) -> dict[str, Any]:
    """Charge the visitor, store the scan and queue it.

    Nothing here waits, so two requests cannot both take the last place.
    """
    with Session(queue.engine, expire_on_commit=False) as session:
        queue.check_space()
        charge_quota(session, scan.client_ip_hash, "count")
        session.add(scan)
        session.commit()
    position = queue.submit(make_job())
    return {"id": scan.id, "status": scan.status, "queue_position": position}


async def _create_endpoint_scan(request: Request, body: EndpointSubmission) -> dict[str, Any]:
    """Mode A."""
    meta_provider = openai_compat_meta_provider(body.base_url)  # checks the URL's shape
    pinned = await asyncio.to_thread(check_url, body.base_url)
    scan = Scan(
        mode="endpoint",
        target_label=f"{pinned.host} {body.model}",
        model_name=body.model,
        base_url_host=pinned.host,
        item_count=ITEMS_PER_CONFIG * len(SCAN_CONFIGS),
        configs_json=json.dumps(SCAN_CONFIGS),
        is_public=body.public,
        client_ip_hash=_visitor(request),
        **await asyncio.to_thread(version_fields),
        runtime="openai-compat",
    )
    key = body.api_key.get_secret_value() if body.api_key else None

    def make_job() -> ScanJob:
        factory = openai_compat_llm_factory(body.base_url, key, pinned=pinned)
        return ScanJob(scan.id, factory, meta_provider)

    return _submit(_queue(request), scan, make_job)


async def _create_blackbox_scan(request: Request, body: BlackboxSubmission) -> dict[str, Any]:
    """Mode B."""
    check_template(body.request_template)
    pinned = await asyncio.to_thread(check_url, body.endpoint_url)
    scan = await asyncio.to_thread(
        new_scan,
        pinned.host,
        body.request_template,
        body.response_path,
        body.canary,
        is_public=body.public,
        client_ip_hash=_visitor(request),
    )

    def make_job() -> ScanJob:
        target = BlackboxTarget(
            body.endpoint_url, body.request_template, body.response_path, pinned=pinned
        )
        return ScanJob(scan.id, blackbox=target)

    return _submit(_queue(request), scan, make_job)


async def _create_notebook_scan(request: Request, body: PytorchSubmission) -> dict[str, Any]:
    """Mode C: check the link and wait for the card. The model runs on the visitor's GPU."""
    engine, visitor = _queue(request).engine, _visitor(request)
    try:
        repo, revision = parse_link(body.hf_repo)
        if body.revision:
            check_revision(revision := body.revision)
        with Session(engine) as session:
            charge_quota(session, visitor, "link_checks")
            session.commit()
        token = body.hf_token.get_secret_value() if body.hf_token else None
        info = await asyncio.to_thread(check_repo, repo, revision, token)
    except QuotaError as exc:
        raise HTTPException(status_code=429, detail=str(exc)) from None
    except HfModelError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    except HubUnavailableError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from None

    scan = Scan(
        mode="pytorch",
        status="awaiting_notebook",
        target_label=f"hf:{info.repo}@{info.sha}",
        model_name=info.repo,
        hf_repo=info.repo,
        hf_revision_sha=info.sha,
        param_count=info.param_count,
        architecture=info.architecture,
        item_count=ITEMS_PER_CONFIG * len(SCAN_CONFIGS),
        configs_json=json.dumps(SCAN_CONFIGS),
        is_public=body.public,
        client_ip_hash=visitor,
        runtime="ollama-import",
        **await asyncio.to_thread(version_fields),
    )
    scan.import_token_hash = hashlib.sha256(make_import_token(scan.id).encode()).hexdigest()
    with Session(engine, expire_on_commit=False) as session:
        session.add(scan)
        session.commit()
    return {"id": scan.id, "status": scan.status, "queue_position": None}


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
def get_badge(scan_id: str, request: Request) -> Response:
    """The badge of a public, finished scan."""
    with Session(_queue(request).engine) as session:
        scan = _get_scan(session, scan_id)
        if not scan.is_public or not scan.summary_json:
            raise HTTPException(status_code=404, detail="This scan has no public badge.")
        svg = render_badge(json.loads(scan.summary_json), self_reported=scan.mode == "pytorch")
    return Response(svg, media_type="image/svg+xml")


@router.get("/{scan_id}/notebook.ipynb")
def get_notebook(scan_id: str, request: Request) -> JSONResponse:
    """The prefilled notebook of a Mode C scan that still waits for its card."""
    with Session(_queue(request).engine) as session:
        scan = _get_scan(session, scan_id)
        if scan.status != "awaiting_notebook":
            raise HTTPException(status_code=404, detail="This scan has no notebook.")
        try:
            notebook = make_notebook(scan)
        except UnknownCommitError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from None
    return JSONResponse(
        notebook,
        media_type="application/x-ipynb+json",
        headers={"content-disposition": 'attachment; filename="canarylab_model_scan.ipynb"'},
    )
