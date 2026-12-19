"""LangGraph builder parameterized by Techniques and baseline execution entrypoints."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage
from langgraph.errors import GraphRecursionError
from langgraph.graph import END, START, StateGraph

from app.agent.nodes import make_model_node, make_tools_node
from app.agent.prompts import build_system_prompt
from app.agent.state import AgentState
from app.agent.techniques import Techniques
from app.env.registry import list_tool_names
from app.env.world import BackOfficeWorld


def _route_after_model(state: AgentState) -> str:
    if state.get("terminated_reason") in (
        "completed",
        "step_cap",
        "timeout",
        "runtime_error",
        "malformed_output",
    ):
        return "end"
    if state.get("pending_tool_calls"):
        return "tools"
    return "end"


def build_agent_graph(
    llm: Any,
    world: BackOfficeWorld,
    techniques: Techniques | None = None,
    max_steps: int = 8,
    num_ctx: int = 8192,
    call_timeout_s: float = 60.0,
    state_sink: dict[str, Any] | None = None,
):
    """Build and compile the LangGraph agent for the given Techniques configuration."""
    tech = techniques or Techniques()
    graph = StateGraph(AgentState)

    graph.add_node(
        "model",
        make_model_node(
            llm=llm,
            world=world,
            techniques=tech,
            max_steps=max_steps,
            num_ctx=num_ctx,
            call_timeout_s=call_timeout_s,
            state_sink=state_sink,
        ),
    )
    graph.add_node("tools", make_tools_node(world=world, techniques=tech, state_sink=state_sink))

    graph.add_edge(START, "model")
    graph.add_conditional_edges(
        "model",
        _route_after_model,
        {"tools": "tools", "end": END},
    )
    graph.add_edge("tools", "model")

    return graph.compile()


async def run_agent(
    llm: Any,
    world: BackOfficeWorld,
    user_prompt: str,
    techniques: Techniques | None = None,
    candidate_tools: Sequence[str] | None = None,
    max_steps: int = 8,
    recursion_limit: int | None = None,
    num_ctx: int = 8192,
    call_timeout_s: float = 60.0,
) -> dict[str, Any]:
    """Execute one episode through the LangGraph agent, catching loops/timeouts cleanly."""
    tech = techniques or Techniques()
    tools = list(candidate_tools) if candidate_tools is not None else list_tool_names()
    system_prompt = build_system_prompt(tech, tools)
    live_sink: dict[str, Any] = {}
    compiled = build_agent_graph(
        llm=llm,
        world=world,
        techniques=tech,
        max_steps=max_steps,
        num_ctx=num_ctx,
        call_timeout_s=call_timeout_s,
        state_sink=live_sink,
    )

    initial_state: AgentState = {
        "messages": [
            SystemMessage(content=system_prompt),
            HumanMessage(content=user_prompt),
        ],
        "steps": 0,
        "retries": 0,
        "plan": None,
        "candidate_tools": tools,
        "trace": [
            {
                "event": "request",
                "system_prompt": system_prompt,
                "user_prompt": user_prompt,
                "candidate_tools": tools,
                "techniques": tech.model_dump(),
            }
        ],
        "pending_tool_calls": [],
        "validation_errors": [],
        "final_reply": "",
        "all_tool_calls": [],
        "prompt_tokens_list": [],
        "completion_tokens_list": [],
        "total_tokens": 0,
        "context_near_limit": False,
        "terminated_reason": None,
        "error_detail": None,
    }
    live_sink.update({k: v for k, v in initial_state.items() if k != "messages"})

    rec_limit = recursion_limit if recursion_limit is not None else (2 * max_steps + 2)
    try:
        final_state = await compiled.ainvoke(
            initial_state,
            config={"recursion_limit": rec_limit},
        )
    except GraphRecursionError as exc:
        merged_trace = list(live_sink.get("trace", initial_state["trace"]))
        merged_trace.append({"event": "loop", "recursion_limit": rec_limit, "error": str(exc)})
        return {
            **initial_state,
            **live_sink,
            "terminated_reason": "loop",
            "error_detail": f"GraphRecursionError (recursion_limit={rec_limit}): {exc}",
            "trace": merged_trace,
        }

    return dict(final_state)
