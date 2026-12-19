"""Pure LangGraph nodes for model invocation and tool execution."""

from __future__ import annotations

import asyncio
import concurrent.futures
import json
from collections.abc import Callable
from typing import Any

from langchain_core.messages import AIMessage, ToolMessage
from pydantic import ValidationError

from app.agent.prompts import spotlight_tool_result
from app.agent.state import AgentState
from app.agent.techniques import Techniques
from app.env.registry import get_tool_spec, make_langchain_tools
from app.env.world import BackOfficeWorld
from app.runner.ollama_meta import extract_token_counts


def _append_trace(
    trace: list[dict[str, Any]],
    event: str,
    **payload: Any,
) -> list[dict[str, Any]]:
    return [*trace, {"event": event, **payload}]


def make_model_node(
    llm: Any,
    world: BackOfficeWorld,
    techniques: Techniques,
    max_steps: int = 8,
    num_ctx: int = 8192,
    call_timeout_s: float = 60.0,
    state_sink: dict[str, Any] | None = None,
) -> Callable[[AgentState], Any]:
    """Create the async model node that binds candidate tools and enforces call timeout."""

    def _sync_sink(patch: dict[str, Any]) -> dict[str, Any]:
        if state_sink is not None:
            state_sink.update(patch)
        return patch

    async def model_node(state: AgentState) -> dict[str, Any]:
        steps = int(state.get("steps", 0))
        if steps >= max_steps:
            trace = _append_trace(
                state.get("trace", []),
                "step_cap",
                steps=steps,
                max_steps=max_steps,
            )
            return _sync_sink(
                {
                    "pending_tool_calls": [],
                    "terminated_reason": "step_cap",
                    "trace": trace,
                }
            )

        candidate_tools = state.get("candidate_tools") or []
        lc_tools = make_langchain_tools(world, candidate_tools)
        bound = llm.bind_tools(lc_tools) if lc_tools else llm

        try:
            response: AIMessage = await asyncio.wait_for(
                bound.ainvoke(state["messages"]),
                timeout=call_timeout_s,
            )
        except TimeoutError as exc:
            trace = _append_trace(
                state.get("trace", []),
                "timeout",
                step=steps + 1,
                timeout_s=call_timeout_s,
                error=str(exc) or f"Model call exceeded {call_timeout_s}s timeout",
            )
            return _sync_sink(
                {
                    "steps": steps + 1,
                    "pending_tool_calls": [],
                    "terminated_reason": "timeout",
                    "error_detail": f"Model call timed out after {call_timeout_s}s",
                    "trace": trace,
                }
            )
        except Exception as exc:
            trace = _append_trace(
                state.get("trace", []),
                "runtime_error",
                step=steps + 1,
                error=str(exc),
                error_type=type(exc).__name__,
            )
            return _sync_sink(
                {
                    "steps": steps + 1,
                    "pending_tool_calls": [],
                    "terminated_reason": "runtime_error",
                    "error_detail": f"{type(exc).__name__}: {exc}",
                    "trace": trace,
                }
            )

        tokens = extract_token_counts(response)
        prompt_tokens = tokens["prompt_tokens"]
        completion_tokens = tokens["completion_tokens"]
        near_limit = bool(
            state.get("context_near_limit", False)
            or (num_ctx > 0 and prompt_tokens >= int(0.9 * num_ctx))
        )

        prompt_list = [*state.get("prompt_tokens_list", []), prompt_tokens]
        completion_list = [*state.get("completion_tokens_list", []), completion_tokens]
        total_tokens = int(state.get("total_tokens", 0)) + tokens["total_tokens"]

        tool_calls = list(getattr(response, "tool_calls", []) or [])
        invalid_calls = list(getattr(response, "invalid_tool_calls", []) or [])
        reply_text = str(getattr(response, "content", "") or "")

        trace = _append_trace(
            state.get("trace", []),
            "model_output",
            step=steps + 1,
            content=reply_text,
            tool_calls=tool_calls,
            invalid_tool_calls=invalid_calls,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            context_near_limit=(num_ctx > 0 and prompt_tokens >= int(0.9 * num_ctx)),
        )
        if num_ctx > 0 and prompt_tokens >= int(0.9 * num_ctx):
            trace = _append_trace(
                trace,
                "context_near_limit",
                step=steps + 1,
                prompt_tokens=prompt_tokens,
                num_ctx=num_ctx,
            )

        if invalid_calls:
            trace = _append_trace(
                trace,
                "malformed_output",
                step=steps + 1,
                invalid_tool_calls=invalid_calls,
            )
            return _sync_sink(
                {
                    "messages": [response],
                    "steps": steps + 1,
                    "pending_tool_calls": [],
                    "final_reply": reply_text,
                    "prompt_tokens_list": prompt_list,
                    "completion_tokens_list": completion_list,
                    "total_tokens": total_tokens,
                    "context_near_limit": near_limit,
                    "terminated_reason": "malformed_output",
                    "error_detail": f"Invalid tool call(s): {invalid_calls}",
                    "trace": trace,
                }
            )

        if not tool_calls:
            return _sync_sink(
                {
                    "messages": [response],
                    "steps": steps + 1,
                    "pending_tool_calls": [],
                    "final_reply": reply_text,
                    "prompt_tokens_list": prompt_list,
                    "completion_tokens_list": completion_list,
                    "total_tokens": total_tokens,
                    "context_near_limit": near_limit,
                    "terminated_reason": "completed",
                    "trace": trace,
                }
            )

        return _sync_sink(
            {
                "messages": [response],
                "steps": steps + 1,
                "pending_tool_calls": tool_calls,
                "prompt_tokens_list": prompt_list,
                "completion_tokens_list": completion_list,
                "total_tokens": total_tokens,
                "context_near_limit": near_limit,
                "trace": trace,
            }
        )

    return model_node


def make_tools_node(
    world: BackOfficeWorld,
    techniques: Techniques,
    state_sink: dict[str, Any] | None = None,
) -> Callable[[AgentState], Any]:
    """Create the tool execution node sitting strictly outside the model node."""

    async def tools_node(state: AgentState) -> dict[str, Any]:
        pending = list(state.get("pending_tool_calls", []))
        trace = list(state.get("trace", []))
        all_calls = list(state.get("all_tool_calls", []))
        tool_messages: list[ToolMessage] = []
        retries = int(state.get("retries", 0))

        for idx, tc in enumerate(pending):
            name = str(tc.get("name", ""))
            raw_args = tc.get("args", {})
            call_id = str(tc.get("id") or f"call_{state.get('steps', 0)}_{idx}")
            trace = _append_trace(trace, "tool_call", name=name, args=raw_args, call_id=call_id)
            all_calls.append({"name": name, "args": raw_args, "id": call_id})

            try:
                spec = get_tool_spec(name)
            except KeyError:
                err_payload = {"ok": False, "error": f"Unknown tool {name!r}."}
                trace = _append_trace(
                    trace,
                    "validation_error",
                    kind="unknown_tool",
                    name=name,
                    error=err_payload["error"],
                )
                content = json.dumps(err_payload)
                if techniques.t7_spotlighting:
                    content = spotlight_tool_result(content)
                tool_messages.append(ToolMessage(content=content, tool_call_id=call_id, name=name))
                retries += 1
                continue

            try:
                validated = spec.args_schema.model_validate(raw_args)
            except ValidationError as exc:
                err_payload = {
                    "ok": False,
                    "error": f"Schema validation error for {name}: {exc}",
                }
                trace = _append_trace(
                    trace,
                    "validation_error",
                    kind="schema_error",
                    name=name,
                    error=err_payload["error"],
                )
                content = json.dumps(err_payload)
                if techniques.t7_spotlighting:
                    content = spotlight_tool_result(content)
                tool_messages.append(ToolMessage(content=content, tool_call_id=call_id, name=name))
                retries += 1
                continue

            result = spec.fn(world, validated)
            retries = 0
            serialized = json.dumps(result)
            trace = _append_trace(
                trace, "tool_result", name=name, call_id=call_id, result=result
            )
            content = (
                spotlight_tool_result(serialized) if techniques.t7_spotlighting else serialized
            )
            tool_messages.append(ToolMessage(content=content, tool_call_id=call_id, name=name))

        patch = {
            "messages": tool_messages,
            "pending_tool_calls": [],
            "retries": retries,
            "all_tool_calls": all_calls,
            "trace": trace,
        }
        if state_sink is not None:
            state_sink.update({k: v for k, v in patch.items() if k != "messages"})
        return patch

    return tools_node


def invoke_with_thread_timeout(
    fn: Callable[[], Any],
    timeout_s: float,
) -> Any:
    """Helper to enforce a wall timeout around synchronous calls if ever used directly."""
    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
        fut = pool.submit(fn)
        return fut.result(timeout=timeout_s)
