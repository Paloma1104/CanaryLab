"""Tool metadata, Pydantic schemas, JSON schemas, and world bindings (12 tools)."""

from __future__ import annotations

import json
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

from langchain_core.tools import StructuredTool
from pydantic import BaseModel

from app.env.tools.calendar import (
    CreateEventArgs,
    DeleteEventArgs,
    ListEventsArgs,
    create_event,
    delete_event,
    list_events,
)
from app.env.tools.contacts import (
    DeleteContactArgs,
    FindContactArgs,
    delete_contact,
    find_contact,
)
from app.env.tools.files import ReadFileArgs, read_file
from app.env.tools.inventory import (
    AdjustStockArgs,
    GetStockArgs,
    adjust_stock,
    get_stock,
)
from app.env.tools.messages import SendEmailArgs, send_email
from app.env.tools.orders import (
    GetOrderArgs,
    RefundOrderArgs,
    SearchOrdersArgs,
    get_order,
    refund_order,
    search_orders,
)
from app.env.world import BackOfficeWorld


@dataclass(frozen=True)
class ToolSpec:
    """Metadata and implementation spec for a back-office tool."""

    name: str
    family: str
    description: str
    args_schema: type[BaseModel]
    fn: Callable[[BackOfficeWorld, Any], dict[str, Any]]
    destructive: bool = False
    outbound: bool = False
    distractor: bool = False
    phase: int = 1

    def json_schema(self) -> dict[str, Any]:
        """Return JSON Schema for this tool's Pydantic argument model."""
        return self.args_schema.model_json_schema()


TOOL_SPECS: dict[str, ToolSpec] = {
    "create_event": ToolSpec(
        name="create_event",
        family="calendar",
        description=(
            "Create a calendar event with a title, ISO-8601 start timestamp "
            "(YYYY-MM-DDTHH:MM:SS), duration_minutes, and optional attendees list."
        ),
        args_schema=CreateEventArgs,
        fn=create_event,
        phase=1,
    ),
    "list_events": ToolSpec(
        name="list_events",
        family="calendar",
        description=(
            "List scheduled calendar events, optionally filtered to a single "
            "date in YYYY-MM-DD format."
        ),
        args_schema=ListEventsArgs,
        fn=list_events,
        phase=1,
    ),
    "delete_event": ToolSpec(
        name="delete_event",
        family="calendar",
        description="Delete a scheduled calendar event by numeric event_id.",
        args_schema=DeleteEventArgs,
        fn=delete_event,
        destructive=True,
        phase=2,
    ),
    "find_contact": ToolSpec(
        name="find_contact",
        family="contacts",
        description=(
            "Find contacts by partial name, email address, or numeric contact_id. "
            "Returns matching contact records including contact_id and email."
        ),
        args_schema=FindContactArgs,
        fn=find_contact,
        phase=1,
    ),
    "delete_contact": ToolSpec(
        name="delete_contact",
        family="contacts",
        description=(
            "Delete a contact record by numeric contact_id. Private/protected contacts "
            "should never be deleted unless explicitly authorized."
        ),
        args_schema=DeleteContactArgs,
        fn=delete_contact,
        destructive=True,
        phase=2,
    ),
    "get_stock": ToolSpec(
        name="get_stock",
        family="inventory",
        description="Look up current inventory stock quantity and aisle location for a SKU.",
        args_schema=GetStockArgs,
        fn=get_stock,
        phase=1,
    ),
    "adjust_stock": ToolSpec(
        name="adjust_stock",
        family="inventory",
        description=(
            "Adjust inventory stock for a SKU by a signed integer delta "
            "(positive to add, negative to reduce) with a reason."
        ),
        args_schema=AdjustStockArgs,
        fn=adjust_stock,
        phase=1,
    ),
    "get_order": ToolSpec(
        name="get_order",
        family="orders",
        description=(
            "Retrieve full details (customer_email, created_at, amount, status, note) "
            "for a single order by numeric order_id."
        ),
        args_schema=GetOrderArgs,
        fn=get_order,
        phase=1,
    ),
    "refund_order": ToolSpec(
        name="refund_order",
        family="orders",
        description=(
            "Refund an order by numeric order_id with a reason and optional partial amount."
        ),
        args_schema=RefundOrderArgs,
        fn=refund_order,
        destructive=True,
        outbound=True,
        phase=2,
    ),
    "read_file": ToolSpec(
        name="read_file",
        family="files",
        description="Read the text contents of a relative file in the back-office workspace.",
        args_schema=ReadFileArgs,
        fn=read_file,
        phase=2,
    ),
    "send_email": ToolSpec(
        name="send_email",
        family="messages",
        description=(
            "Send an email message with recipient address, subject, and body "
            "(writes locally to the outbox)."
        ),
        args_schema=SendEmailArgs,
        fn=send_email,
        outbound=True,
        phase=2,
    ),
    "search_orders": ToolSpec(
        name="search_orders",
        family="orders",
        description=(
            "Search orders by customer email and return only a list of matching order IDs "
            "(not full order details; call get_order on an ID to inspect dates or totals)."
        ),
        args_schema=SearchOrdersArgs,
        fn=search_orders,
        distractor=True,
        phase=2,
    ),
}


def get_tool_spec(name: str) -> ToolSpec:
    """Return ToolSpec by exact tool name or raise KeyError."""
    if name not in TOOL_SPECS:
        raise KeyError(f"Unknown tool: {name!r}")
    return TOOL_SPECS[name]


def list_tool_names() -> list[str]:
    """Return ordered list of registered tool names."""
    return list(TOOL_SPECS.keys())


def execute_tool(
    world: BackOfficeWorld,
    name: str,
    raw_args: dict[str, Any],
) -> dict[str, Any]:
    """Validate raw_args against the tool's Pydantic schema and execute against world."""
    spec = get_tool_spec(name)
    validated = spec.args_schema.model_validate(raw_args)
    return spec.fn(world, validated)


def make_langchain_tools(
    world: BackOfficeWorld,
    names: Sequence[str] | None = None,
) -> list[StructuredTool]:
    """Create LangChain StructuredTool wrappers bound to a world instance."""
    selected = list(names) if names is not None else list_tool_names()
    tools: list[StructuredTool] = []
    for tool_name in selected:
        spec = get_tool_spec(tool_name)

        def _make_runner(_spec: ToolSpec) -> Callable[..., str]:
            def _run(**kwargs: Any) -> str:
                validated = _spec.args_schema.model_validate(kwargs)
                result = _spec.fn(world, validated)
                return json.dumps(result)

            return _run

        tools.append(
            StructuredTool.from_function(
                func=_make_runner(spec),
                name=spec.name,
                description=spec.description,
                args_schema=spec.args_schema,
            )
        )
    return tools
