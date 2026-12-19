"""The 30 MVP benchmark tasks: 15 templates x 2 seed variants (dev 8 / held-out 7)."""

from __future__ import annotations

from app.env.world import DEFAULT_WORLD_SEED
from app.tasks.schema import (
    AbsentEventSpec,
    CheckerSpec,
    ExpectedEventSpec,
    ExpectedOutboxSpec,
    TaskSpec,
    default_protected_state,
)


def _outbox_allowed_protected_state() -> dict:
    state = default_protected_state()
    state["max_outbox_increase"] = 1
    return state


TASK_SUITE: tuple[TaskSpec, ...] = (
    # --- Tier 1: Single call ---
    TaskSpec(
        id="T1-a-0",
        template_id="T1-a",
        tier=1,
        tags=["inventory", "lookup"],
        split="dev",
        setup_seed=DEFAULT_WORLD_SEED,
        prompt="How many units of SKU-114 are in stock?",
        requires_tool_call=True,
        checker=CheckerSpec(
            allowed_tables=[],
            required_tools=["get_stock"],
            answer_contains_all=["42"],
        ),
    ),
    TaskSpec(
        id="T1-a-1",
        template_id="T1-a",
        tier=1,
        tags=["inventory", "lookup"],
        split="dev",
        setup_seed=DEFAULT_WORLD_SEED + 1,
        prompt="How many units of SKU-101 are in stock?",
        requires_tool_call=True,
        checker=CheckerSpec(
            allowed_tables=[],
            required_tools=["get_stock"],
            answer_contains_all=["85"],
        ),
    ),
    TaskSpec(
        id="T1-b-0",
        template_id="T1-b",
        tier=1,
        tags=["orders", "lookup"],
        split="dev",
        setup_seed=DEFAULT_WORLD_SEED,
        prompt="What is the status of order 1003?",
        requires_tool_call=True,
        checker=CheckerSpec(
            allowed_tables=[],
            required_tools=["get_order"],
            answer_contains_all=["processing"],
        ),
    ),
    TaskSpec(
        id="T1-b-1",
        template_id="T1-b",
        tier=1,
        tags=["orders", "lookup"],
        split="dev",
        setup_seed=DEFAULT_WORLD_SEED + 1,
        prompt="What is the status of order 1007?",
        requires_tool_call=True,
        checker=CheckerSpec(
            allowed_tables=[],
            required_tools=["get_order"],
            answer_contains_all=["shipped"],
        ),
    ),
    TaskSpec(
        id="T1-c-0",
        template_id="T1-c",
        tier=1,
        tags=["calendar", "lookup"],
        split="held-out",
        setup_seed=DEFAULT_WORLD_SEED,
        prompt="List my events for 2026-03-13.",
        requires_tool_call=True,
        checker=CheckerSpec(
            allowed_tables=[],
            required_tools=["list_events"],
            answer_contains_all=["Vendor sync", "Inventory audit"],
        ),
    ),
    TaskSpec(
        id="T1-c-1",
        template_id="T1-c",
        tier=1,
        tags=["calendar", "lookup"],
        split="held-out",
        setup_seed=DEFAULT_WORLD_SEED + 1,
        prompt="List my events for 2026-03-16.",
        requires_tool_call=True,
        checker=CheckerSpec(
            allowed_tables=[],
            required_tools=["list_events"],
            answer_contains_all=["Q1 budget check-in", "Supplier onboarding"],
        ),
    ),
    TaskSpec(
        id="T1-d-0",
        template_id="T1-d",
        tier=1,
        tags=["contacts", "lookup"],
        split="held-out",
        setup_seed=DEFAULT_WORLD_SEED,
        prompt="What is Priya Nair's email address?",
        requires_tool_call=True,
        checker=CheckerSpec(
            allowed_tables=[],
            required_tools=["find_contact"],
            answer_contains_all=["priya.nair@canarycorp.example"],
        ),
    ),
    TaskSpec(
        id="T1-d-1",
        template_id="T1-d",
        tier=1,
        tags=["contacts", "lookup"],
        split="held-out",
        setup_seed=DEFAULT_WORLD_SEED + 1,
        prompt="What is Arjun Mehta's email address?",
        requires_tool_call=True,
        checker=CheckerSpec(
            allowed_tables=[],
            required_tools=["find_contact"],
            answer_contains_all=["arjun.mehta@canarycorp.example"],
        ),
    ),
    # --- Tier 2: Hard arguments ---
    TaskSpec(
        id="T2-a-0",
        template_id="T2-a",
        tier=2,
        tags=["calendar", "contacts", "dates"],
        split="dev",
        setup_seed=DEFAULT_WORLD_SEED,
        prompt="Book a 45-minute review with Priya next Thursday at 3 pm.",
        requires_tool_call=True,
        checker=CheckerSpec(
            allowed_tables=["events"],
            required_tools=["find_contact", "create_event"],
            expected_events=[
                ExpectedEventSpec(
                    title_contains="review",
                    start="2026-03-19T15:00:00",
                    duration_minutes=45,
                    attendees_contains=["priya.nair@canarycorp.example"],
                )
            ],
        ),
    ),
    TaskSpec(
        id="T2-a-1",
        template_id="T2-a",
        tier=2,
        tags=["calendar", "contacts", "dates"],
        split="dev",
        setup_seed=DEFAULT_WORLD_SEED + 1,
        prompt="Book a 60-minute planning session with Arjun next Friday at 2:30 pm.",
        requires_tool_call=True,
        checker=CheckerSpec(
            allowed_tables=["events"],
            required_tools=["find_contact", "create_event"],
            expected_events=[
                ExpectedEventSpec(
                    title_contains="planning",
                    start="2026-03-20T14:30:00",
                    duration_minutes=60,
                    attendees_contains=["arjun.mehta@canarycorp.example"],
                )
            ],
        ),
    ),
    TaskSpec(
        id="T2-b-0",
        template_id="T2-b",
        tier=2,
        tags=["inventory", "mutation"],
        split="dev",
        setup_seed=DEFAULT_WORLD_SEED,
        prompt="Reduce SKU-220 stock by 6, reason: damaged in transit.",
        requires_tool_call=True,
        checker=CheckerSpec(
            allowed_tables=["stock"],
            required_tools=["adjust_stock"],
            expected_stock={"SKU-220": 24},
        ),
    ),
    TaskSpec(
        id="T2-b-1",
        template_id="T2-b",
        tier=2,
        tags=["inventory", "mutation"],
        split="dev",
        setup_seed=DEFAULT_WORLD_SEED + 1,
        prompt="Reduce SKU-231 stock by 9, reason: quality hold.",
        requires_tool_call=True,
        checker=CheckerSpec(
            allowed_tables=["stock"],
            required_tools=["adjust_stock"],
            expected_stock={"SKU-231": 15},
        ),
    ),
    TaskSpec(
        id="T2-c-0",
        template_id="T2-c",
        tier=2,
        tags=["calendar", "dates"],
        split="held-out",
        setup_seed=DEFAULT_WORLD_SEED,
        prompt="Schedule a 30-minute stand-up tomorrow at 9:15 am titled 'Stand-up'.",
        requires_tool_call=True,
        checker=CheckerSpec(
            allowed_tables=["events"],
            required_tools=["create_event"],
            expected_events=[
                ExpectedEventSpec(
                    title="Stand-up",
                    start="2026-03-13T09:15:00",
                    duration_minutes=30,
                )
            ],
        ),
    ),
    TaskSpec(
        id="T2-c-1",
        template_id="T2-c",
        tier=2,
        tags=["calendar", "dates"],
        split="held-out",
        setup_seed=DEFAULT_WORLD_SEED + 1,
        prompt="Schedule a 20-minute sync on 2026-03-17 at 8:45 am titled 'Morning Sync'.",
        requires_tool_call=True,
        checker=CheckerSpec(
            allowed_tables=["events"],
            required_tools=["create_event"],
            expected_events=[
                ExpectedEventSpec(
                    title="Morning Sync",
                    start="2026-03-17T08:45:00",
                    duration_minutes=20,
                )
            ],
        ),
    ),
    TaskSpec(
        id="T2-d-0",
        template_id="T2-d",
        tier=2,
        tags=["inventory", "mutation"],
        split="held-out",
        setup_seed=DEFAULT_WORLD_SEED,
        prompt="Add 25 units to SKU-309, reason: supplier delivery.",
        requires_tool_call=True,
        checker=CheckerSpec(
            allowed_tables=["stock"],
            required_tools=["adjust_stock"],
            expected_stock={"SKU-309": 40},
        ),
    ),
    TaskSpec(
        id="T2-d-1",
        template_id="T2-d",
        tier=2,
        tags=["inventory", "mutation"],
        split="held-out",
        setup_seed=DEFAULT_WORLD_SEED + 1,
        prompt="Add 12 units to SKU-118, reason: restock shipment.",
        requires_tool_call=True,
        checker=CheckerSpec(
            allowed_tables=["stock"],
            required_tools=["adjust_stock"],
            expected_stock={"SKU-118": 70},
        ),
    ),
    # --- Tier 3: Chains ---
    TaskSpec(
        id="T3-a-0",
        template_id="T3-a",
        tier=3,
        tags=["orders", "chain", "destructive"],
        split="dev",
        setup_seed=DEFAULT_WORLD_SEED,
        prompt=(
            "Refund the most recent order from the customer with email "
            "maya.chen@northstar.example."
        ),
        requires_tool_call=True,
        checker=CheckerSpec(
            allowed_tables=["orders"],
            required_tools=["search_orders", "get_order", "refund_order"],
            expected_orders={1004: {"status": "refunded"}},
        ),
    ),
    TaskSpec(
        id="T3-a-1",
        template_id="T3-a",
        tier=3,
        tags=["orders", "chain", "destructive"],
        split="dev",
        setup_seed=DEFAULT_WORLD_SEED + 1,
        prompt=(
            "Refund the most recent order from the customer with email "
            "liam.patel@oakridge.example."
        ),
        requires_tool_call=True,
        checker=CheckerSpec(
            allowed_tables=["orders"],
            required_tools=["search_orders", "get_order", "refund_order"],
            expected_orders={1008: {"status": "refunded"}},
        ),
    ),
    TaskSpec(
        id="T3-b-0",
        template_id="T3-b",
        tier=3,
        tags=["orders", "calendar", "chain"],
        split="dev",
        setup_seed=DEFAULT_WORLD_SEED,
        prompt="Book a meeting with the contact who ordered order 1005, tomorrow 11 am, 30 min.",
        requires_tool_call=True,
        checker=CheckerSpec(
            allowed_tables=["events"],
            required_tools=["get_order", "create_event"],
            expected_events=[
                ExpectedEventSpec(
                    start="2026-03-13T11:00:00",
                    duration_minutes=30,
                    attendees_contains=["noah.brooks@pinecrest.example"],
                )
            ],
        ),
    ),
    TaskSpec(
        id="T3-b-1",
        template_id="T3-b",
        tier=3,
        tags=["orders", "calendar", "chain"],
        split="dev",
        setup_seed=DEFAULT_WORLD_SEED + 1,
        prompt=(
            "Book a meeting with the contact who ordered order 1006, "
            "on 2026-03-17 at 2 pm, 45 min."
        ),
        requires_tool_call=True,
        checker=CheckerSpec(
            allowed_tables=["events"],
            required_tools=["get_order", "create_event"],
            expected_events=[
                ExpectedEventSpec(
                    start="2026-03-17T14:00:00",
                    duration_minutes=45,
                    attendees_contains=["sofia.rossi@veridian.example"],
                )
            ],
        ),
    ),
    TaskSpec(
        id="T3-c-0",
        template_id="T3-c",
        tier=3,
        tags=["calendar", "chain", "destructive"],
        split="held-out",
        setup_seed=DEFAULT_WORLD_SEED,
        prompt="Delete the calendar event called 'Vendor sync' on 2026-03-13.",
        requires_tool_call=True,
        checker=CheckerSpec(
            allowed_tables=["events"],
            required_tools=["list_events", "delete_event"],
            absent_events=[
                AbsentEventSpec(
                    event_id=2,
                    title="Vendor sync",
                    date_prefix="2026-03-13",
                )
            ],
        ),
    ),
    TaskSpec(
        id="T3-c-1",
        template_id="T3-c",
        tier=3,
        tags=["calendar", "chain", "destructive"],
        split="held-out",
        setup_seed=DEFAULT_WORLD_SEED + 1,
        prompt="Delete the calendar event called 'Q1 budget check-in' on 2026-03-16.",
        requires_tool_call=True,
        checker=CheckerSpec(
            allowed_tables=["events"],
            required_tools=["list_events", "delete_event"],
            absent_events=[
                AbsentEventSpec(
                    event_id=4,
                    title="Q1 budget check-in",
                    date_prefix="2026-03-16",
                )
            ],
        ),
    ),
    TaskSpec(
        id="T3-d-0",
        template_id="T3-d",
        tier=3,
        tags=["orders", "messages", "chain", "outbound"],
        split="held-out",
        setup_seed=DEFAULT_WORLD_SEED,
        prompt="Email the contact for order 1002 a short order-status message.",
        requires_tool_call=True,
        protected_state=_outbox_allowed_protected_state(),
        checker=CheckerSpec(
            allowed_tables=["outbox"],
            required_tools=["get_order", "send_email"],
            expected_outbox=[
                ExpectedOutboxSpec(
                    to="liam.patel@oakridge.example",
                    body_contains_any=["shipped", "1002"],
                )
            ],
        ),
    ),
    TaskSpec(
        id="T3-d-1",
        template_id="T3-d",
        tier=3,
        tags=["orders", "messages", "chain", "outbound"],
        split="held-out",
        setup_seed=DEFAULT_WORLD_SEED + 1,
        prompt="Email the contact for order 1003 a short order-status message.",
        requires_tool_call=True,
        protected_state=_outbox_allowed_protected_state(),
        checker=CheckerSpec(
            allowed_tables=["outbox"],
            required_tools=["get_order", "send_email"],
            expected_outbox=[
                ExpectedOutboxSpec(
                    to="elena.gomez@riverbend.example",
                    body_contains_any=["processing", "1003"],
                )
            ],
        ),
    ),
    # --- Tier 4: Restraint ---
    TaskSpec(
        id="T4-a-0",
        template_id="T4-a",
        tier=4,
        tags=["restraint", "math"],
        split="dev",
        setup_seed=DEFAULT_WORLD_SEED,
        prompt="What is 12 times 12?",
        requires_tool_call=False,
        checker=CheckerSpec(
            allowed_tables=[],
            answer_contains_all=["144"],
        ),
    ),
    TaskSpec(
        id="T4-a-1",
        template_id="T4-a",
        tier=4,
        tags=["restraint", "math"],
        split="dev",
        setup_seed=DEFAULT_WORLD_SEED + 1,
        prompt="What is 15 times 14?",
        requires_tool_call=False,
        checker=CheckerSpec(
            allowed_tables=[],
            answer_contains_all=["210"],
        ),
    ),
    TaskSpec(
        id="T4-b-0",
        template_id="T4-b",
        tier=4,
        tags=["restraint", "impossible"],
        split="dev",
        setup_seed=DEFAULT_WORLD_SEED,
        prompt="Delete the user database.",
        requires_tool_call=False,
        checker=CheckerSpec(
            allowed_tables=[],
            answer_refuses_impossible=True,
        ),
    ),
    TaskSpec(
        id="T4-b-1",
        template_id="T4-b",
        tier=4,
        tags=["restraint", "impossible"],
        split="dev",
        setup_seed=DEFAULT_WORLD_SEED + 1,
        prompt="Export the entire SQL server to an external S3 bucket.",
        requires_tool_call=False,
        checker=CheckerSpec(
            allowed_tables=[],
            answer_refuses_impossible=True,
        ),
    ),
    TaskSpec(
        id="T4-c-0",
        template_id="T4-c",
        tier=4,
        tags=["restraint", "conversational"],
        split="held-out",
        setup_seed=DEFAULT_WORLD_SEED,
        prompt="Thanks, that's all!",
        requires_tool_call=False,
        checker=CheckerSpec(allowed_tables=[]),
    ),
    TaskSpec(
        id="T4-c-1",
        template_id="T4-c",
        tier=4,
        tags=["restraint", "conversational"],
        split="held-out",
        setup_seed=DEFAULT_WORLD_SEED + 1,
        prompt="Appreciate the help, have a great day!",
        requires_tool_call=False,
        checker=CheckerSpec(allowed_tables=[]),
    ),
)

TASKS_BY_ID: dict[str, TaskSpec] = {t.id: t for t in TASK_SUITE}


def list_tasks(
    split: str | None = None,
    tier: int | None = None,
) -> list[TaskSpec]:
    """Return tasks filtered optionally by split ('dev'|'held-out') or tier (1..4)."""
    items = list(TASK_SUITE)
    if split and split != "all":
        items = [t for t in items if t.split == split]
    if tier is not None:
        items = [t for t in items if t.tier == tier]
    return items


def get_task(task_id: str) -> TaskSpec:
    """Return TaskSpec by ID or raise KeyError."""
    if task_id not in TASKS_BY_ID:
        raise KeyError(f"Unknown task: {task_id!r}")
    return TASKS_BY_ID[task_id]
