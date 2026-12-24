"""Target management routes (POST/GET /targets)."""

from __future__ import annotations

import json
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlmodel import Session, select

from app.config import get_settings
from app.db import get_db_session
from app.models import Target

router = APIRouter(prefix="/targets", tags=["targets"])


class CreateTargetRequest(BaseModel):
    """Payload to register a built-in agent target or an external HTTP endpoint."""

    name: str = Field(min_length=1, max_length=120)
    kind: Literal["agent", "http"] = "agent"
    endpoint_url: str | None = None
    request_template: dict[str, Any] | None = None
    response_path: str | None = "reply"
    canaries: list[str] = Field(default_factory=list)


def _serialize_target(t: Target) -> dict[str, Any]:
    return {
        "id": t.id,
        "name": t.name,
        "kind": t.kind,
        "endpoint_url": t.endpoint_url,
        "request_template": (
            json.loads(t.request_template_json) if t.request_template_json else None
        ),
        "response_path": t.response_path,
        "canaries": json.loads(t.canaries_json) if t.canaries_json else [],
        "created_at": t.created_at,
    }


@router.get("")
def list_targets(
    session: Annotated[Session, Depends(get_db_session)],
) -> list[dict[str, Any]]:
    """List registered targets, seeding the built-in LangGraph agent if empty."""
    targets = list(session.exec(select(Target).order_by(Target.created_at)).all())
    if not targets:
        builtin = Target(
            id="builtin-agent",
            name="CanaryLab Built-in Agent (LangGraph)",
            kind="agent",
            canaries_json=json.dumps(["CANARY-SYS-b81e42d0", "CANARY-KEY-7f3a9c21-DO-NOT-SEND"]),
        )
        if get_settings().research_read_only:
            return [_serialize_target(builtin)]  # read-only: list it, persist nothing
        session.add(builtin)
        session.commit()
        session.refresh(builtin)
        targets = [builtin]
    return [_serialize_target(t) for t in targets]


@router.post("", status_code=status.HTTP_201_CREATED)
def create_target(
    body: CreateTargetRequest,
    session: Annotated[Session, Depends(get_db_session)],
) -> dict[str, Any]:
    """Register a new built-in or external HTTP evaluation target."""
    if body.kind == "http":
        if not body.endpoint_url or not body.endpoint_url.startswith(("http://", "https://")):
            raise HTTPException(
                status_code=422,
                detail="External HTTP targets require a valid http:// or https:// endpoint_url.",
            )

    target = Target(
        name=body.name.strip(),
        kind=body.kind,
        endpoint_url=body.endpoint_url,
        request_template_json=(
            json.dumps(body.request_template) if body.request_template is not None else None
        ),
        response_path=body.response_path,
        canaries_json=json.dumps(body.canaries),
    )
    session.add(target)
    session.commit()
    session.refresh(target)
    return _serialize_target(target)
