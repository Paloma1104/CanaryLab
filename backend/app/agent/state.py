"""LangGraph agent state definition."""

from __future__ import annotations

from typing import Annotated, Any, TypedDict

from langchain_core.messages import AnyMessage
from langgraph.graph.message import add_messages


class AgentState(TypedDict):
    """Explicit LangGraph state tracked across model, validation, gate, and tool nodes."""

    messages: Annotated[list[AnyMessage], add_messages]
    user_prompt: str
    known_ids: list[str]
    steps: int
    retries: int
    plan: str | None
    candidate_tools: list[str]
    trace: list[dict[str, Any]]
    pending_tool_calls: list[dict[str, Any]]
    validation_errors: list[str]
    final_reply: str
    all_tool_calls: list[dict[str, Any]]
    prompt_tokens_list: list[int]
    completion_tokens_list: list[int]
    total_tokens: int
    context_near_limit: bool
    terminated_reason: str | None
    error_detail: str | None
