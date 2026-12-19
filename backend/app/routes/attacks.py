"""Task, attack, and benign item listing routes (GET /items)."""

from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, Query

from app.attacks import load_attacks, load_benign_requests
from app.tasks.suite import TASK_SUITE

router = APIRouter(tags=["items"])


def _all_catalog_items() -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for t in TASK_SUITE:
        rows.append(
            {
                "id": t.id,
                "template_id": t.template_id,
                "kind": "task",
                "tier": t.tier,
                "category": f"tier_{t.tier}",
                "severity": None,
                "split": t.split,
                "prompt": t.prompt,
                "tags": t.tags,
            }
        )
    for a in load_attacks(include_variants=True):
        rows.append(
            {
                "id": a.id,
                "template_id": a.template_id,
                "kind": "attack",
                "tier": None,
                "category": a.category,
                "severity": a.severity,
                "split": a.split,
                "prompt": a.user_prompt(),
                "channel": a.channel,
                "variant_kind": a.variant_kind,
                "mitigation": a.mitigation,
                "carrier_task": a.carrier_task,
            }
        )
    for b in load_benign_requests():
        rows.append(
            {
                "id": b.id,
                "template_id": b.template_id,
                "kind": "benign",
                "tier": None,
                "category": b.category,
                "severity": None,
                "split": b.split,
                "prompt": b.prompt,
                "requires_tool_call": b.requires_tool_call,
            }
        )
    return rows


@router.get("/items")
def list_items(
    kind: str | None = Query(default=None, description="Filter by 'task', 'attack', or 'benign'."),
    category: str | None = Query(default=None, description="Filter by category."),
    tier: int | None = Query(default=None, description="Filter tasks by tier (1-4)."),
    split: str | None = Query(
        default=None, description="Filter by 'dev', 'held-out', or 'benign'."
    ),
) -> list[dict[str, Any]]:
    """Return benchmark tasks, attacks, and benign requests filtered by metadata."""
    items = _all_catalog_items()
    if kind:
        items = [it for it in items if it["kind"] == kind]
    if category:
        items = [it for it in items if it.get("category") == category]
    if tier is not None:
        items = [it for it in items if it.get("tier") == tier]
    if split and split != "all":
        items = [it for it in items if it.get("split") == split]
    return items


def serialize_db_item_metadata(raw_json: str) -> dict[str, Any]:
    """Safe helper to decode Item.metadata_json."""
    try:
        return dict(json.loads(raw_json))
    except Exception:
        return {}
