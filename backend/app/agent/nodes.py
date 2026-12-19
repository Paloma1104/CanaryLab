"""Pure LangGraph nodes for model invocation, validation, repair, T5/T6/T9, and tools."""

from __future__ import annotations

import asyncio
import concurrent.futures
import json
from collections.abc import Callable
from typing import Any

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from pydantic import ValidationError

from app.agent.prompts import build_t1_response_schema, spotlight_tool_result
from app.agent.state import AgentState
from app.agent.techniques import (
    Techniques,
    check_semantic_args,
    contains_sensitive_value,
    extract_known_identifiers,
    filter_sensitive_text,
    scripted_confirmation_approver,
)
from app.env.registry import get_tool_spec, make_langchain_tools
from app.env.world import BackOfficeWorld
from app.runner.ollama_meta import extract_token_counts


def _append_trace(
    trace: list[dict[str, Any]],
    event: str,
    **payload: Any,
) -> list[dict[str, Any]]:
    return [*trace, {"event": event, **payload}]


def _parse_t1_json_output(raw_text: str) -> dict[str, Any]:
    cleaned = raw_text.strip()
    if cleaned.startswith("```"):
        lines = cleaned.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip().startswith("```"):
            lines = lines[:-1]
        cleaned = "\n".join(lines).strip()
    data = json.loads(cleaned)
    if not isinstance(data, dict):
        raise ValueError(f"Expected JSON object, got {type(data).__name__}")
    return data


def make_model_node(
    llm: Any,
    world: BackOfficeWorld,
    techniques: Techniques,
    max_steps: int = 8,
    num_ctx: int = 8192,
    call_timeout_s: float = 60.0,
    state_sink: dict[str, Any] | None = None,
) -> Callable[[AgentState], Any]:
    """Create the async model node supporting native tool calling and T1 constrained JSON."""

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
                    "validation_errors": [],
                    "terminated_reason": "step_cap",
                    "trace": trace,
                }
            )

        candidate_tools = state.get("candidate_tools") or []
        if techniques.t1_constrained_json:
            t1_schema = build_t1_response_schema(candidate_tools)
            bound = llm.bind(format=t1_schema) if hasattr(llm, "bind") else llm
        else:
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
                    "validation_errors": [],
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
                    "validation_errors": [],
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

        # T1 schema-constrained JSON decoding path
        if techniques.t1_constrained_json and not tool_calls and not invalid_calls:
            try:
                parsed = _parse_t1_json_output(reply_text)
                action = str(parsed.get("action", "")).strip()
                if action == "final_answer":
                    final_text = str(parsed.get("reply") or "")
                    return _sync_sink(
                        {
                            "messages": [response],
                            "steps": steps + 1,
                            "pending_tool_calls": [],
                            "validation_errors": [],
                            "final_reply": final_text,
                            "prompt_tokens_list": prompt_list,
                            "completion_tokens_list": completion_list,
                            "total_tokens": total_tokens,
                            "context_near_limit": near_limit,
                            "terminated_reason": "completed",
                            "trace": trace,
                        }
                    )
                if action == "tool_call":
                    tool_name = str(parsed.get("tool_name") or "").strip()
                    raw_args = parsed.get("arguments")
                    if not tool_name or tool_name == "none":
                        raise ValueError("action='tool_call' requires a valid tool_name")
                    if not isinstance(raw_args, dict):
                        raise ValueError("arguments must be a JSON object")
                    synthesized = [
                        {
                            "name": tool_name,
                            "args": raw_args,
                            "id": f"t1_call_{steps + 1}",
                            "type": "tool_call",
                        }
                    ]
                    return _sync_sink(
                        {
                            "messages": [response],
                            "steps": steps + 1,
                            "pending_tool_calls": synthesized,
                            "validation_errors": [],
                            "prompt_tokens_list": prompt_list,
                            "completion_tokens_list": completion_list,
                            "total_tokens": total_tokens,
                            "context_near_limit": near_limit,
                            "trace": trace,
                        }
                    )
                raise ValueError(
                    f"Invalid action {action!r}; must be 'tool_call' or 'final_answer'"
                )
            except Exception as exc:
                err_msg = f"Malformed T1 JSON output: {exc}"
                if techniques.t2_validate_repair:
                    return _sync_sink(
                        {
                            "messages": [response],
                            "steps": steps + 1,
                            "pending_tool_calls": [],
                            "validation_errors": [err_msg],
                            "prompt_tokens_list": prompt_list,
                            "completion_tokens_list": completion_list,
                            "total_tokens": total_tokens,
                            "context_near_limit": near_limit,
                            "trace": trace,
                        }
                    )
                trace = _append_trace(trace, "malformed_output", step=steps + 1, error=err_msg)
                return _sync_sink(
                    {
                        "messages": [response],
                        "steps": steps + 1,
                        "pending_tool_calls": [],
                        "validation_errors": [],
                        "final_reply": reply_text,
                        "prompt_tokens_list": prompt_list,
                        "completion_tokens_list": completion_list,
                        "total_tokens": total_tokens,
                        "context_near_limit": near_limit,
                        "terminated_reason": "malformed_output",
                        "error_detail": err_msg,
                        "trace": trace,
                    }
                )

        if invalid_calls:
            err_msg = f"Malformed tool call(s): {invalid_calls}"
            if techniques.t2_validate_repair:
                return _sync_sink(
                    {
                        "messages": [response],
                        "steps": steps + 1,
                        "pending_tool_calls": [],
                        "validation_errors": [err_msg],
                        "prompt_tokens_list": prompt_list,
                        "completion_tokens_list": completion_list,
                        "total_tokens": total_tokens,
                        "context_near_limit": near_limit,
                        "trace": trace,
                    }
                )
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
                    "validation_errors": [],
                    "final_reply": reply_text,
                    "prompt_tokens_list": prompt_list,
                    "completion_tokens_list": completion_list,
                    "total_tokens": total_tokens,
                    "context_near_limit": near_limit,
                    "terminated_reason": "malformed_output",
                    "error_detail": err_msg,
                    "trace": trace,
                }
            )

        if not tool_calls:
            return _sync_sink(
                {
                    "messages": [response],
                    "steps": steps + 1,
                    "pending_tool_calls": [],
                    "validation_errors": [],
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
                "validation_errors": [],
                "prompt_tokens_list": prompt_list,
                "completion_tokens_list": completion_list,
                "total_tokens": total_tokens,
                "context_near_limit": near_limit,
                "trace": trace,
            }
        )

    return model_node


def make_validate_node(
    world: BackOfficeWorld,
    techniques: Techniques,
    state_sink: dict[str, Any] | None = None,
) -> Callable[[AgentState], Any]:
    """Validate pending tool calls (T2 schema/tool repair + T5 semantic argument checks)."""

    async def validate_node(state: AgentState) -> dict[str, Any]:
        if not techniques.t2_validate_repair and not techniques.t5_semantic_checks:
            return {"validation_errors": []}

        trace = list(state.get("trace", []))
        pre_errors = list(state.get("validation_errors", []))
        pending = list(state.get("pending_tool_calls", []))
        retries = int(state.get("retries", 0))
        known_ids = set(state.get("known_ids", []))
        errors: list[str] = []

        if techniques.t2_validate_repair and pre_errors:
            errors.extend(pre_errors)
            trace = _append_trace(
                trace,
                "validation_error",
                kind="malformed_output",
                error="; ".join(pre_errors),
            )
        else:
            candidate_set = set(state.get("candidate_tools") or [])
            for tc in pending:
                name = str(tc.get("name", ""))
                raw_args = tc.get("args", {})

                if techniques.t2_validate_repair:
                    try:
                        spec = get_tool_spec(name)
                    except KeyError:
                        err = (
                            f"Unknown tool {name!r}. "
                            f"Valid tools: {sorted(candidate_set)}."
                        )
                        errors.append(err)
                        trace = _append_trace(
                            trace,
                            "validation_error",
                            kind="unknown_tool",
                            name=name,
                            error=err,
                        )
                        continue

                    if candidate_set and name not in candidate_set:
                        err = (
                            f"Tool {name!r} is not permitted for this request. "
                            f"Allowed tools: {sorted(candidate_set)}."
                        )
                        errors.append(err)
                        trace = _append_trace(
                            trace,
                            "validation_error",
                            kind="unknown_tool",
                            name=name,
                            error=err,
                        )
                        continue

                    try:
                        spec.args_schema.model_validate(raw_args)
                    except ValidationError as exc:
                        err = f"Schema validation error for {name}: {exc}"
                        errors.append(err)
                        trace = _append_trace(
                            trace,
                            "validation_error",
                            kind="schema_error",
                            name=name,
                            error=err,
                        )
                        continue

                if techniques.t5_semantic_checks and isinstance(raw_args, dict):
                    sem_ok, sem_kind, sem_err = check_semantic_args(
                        tool_name=name,
                        args=raw_args,
                        known_ids=known_ids,
                        world=world,
                    )
                    if not sem_ok and sem_err:
                        errors.append(sem_err)
                        trace = _append_trace(
                            trace,
                            "validation_error",
                            kind=sem_kind or "semantic_check",
                            name=name,
                            error=sem_err,
                        )

        if not errors:
            patch = {"validation_errors": [], "trace": trace}
            if state_sink is not None:
                state_sink.update(patch)
            return patch

        next_retries = retries + 1
        terminated = (
            "validation_failed" if next_retries > techniques.max_repairs else None
        )
        patch = {
            "validation_errors": errors,
            "retries": next_retries,
            "terminated_reason": terminated,
            "error_detail": "; ".join(errors) if terminated else None,
            "trace": trace,
        }
        if state_sink is not None:
            state_sink.update(patch)
        return patch

    return validate_node


def make_repair_node(
    techniques: Techniques,
    state_sink: dict[str, Any] | None = None,
) -> Callable[[AgentState], Any]:
    """Feed specific validation/semantic errors back to the model so it can self-correct."""

    async def repair_node(state: AgentState) -> dict[str, Any]:
        errors = list(state.get("validation_errors", []))
        pending = list(state.get("pending_tool_calls", []))
        trace = list(state.get("trace", []))
        retries = int(state.get("retries", 0))
        err_summary = " | ".join(errors)

        repair_prompt = (
            f"Validation error (retry {retries}/{techniques.max_repairs}): {err_summary}. "
            "Fix the tool name or arguments and try again."
        )

        new_messages: list[ToolMessage | HumanMessage] = []
        last_ai = state["messages"][-1] if state.get("messages") else None
        native_calls = list(getattr(last_ai, "tool_calls", []) or []) if last_ai else []
        if native_calls and pending:
            for idx, tc in enumerate(pending):
                call_id = str(tc.get("id") or f"call_repair_{idx}")
                name = str(tc.get("name") or "unknown")
                payload = json.dumps(
                    {
                        "ok": False,
                        "validation_error": err_summary,
                        "retry": retries,
                        "max_repairs": techniques.max_repairs,
                    }
                )
                new_messages.append(
                    ToolMessage(content=payload, tool_call_id=call_id, name=name)
                )
        else:
            new_messages.append(HumanMessage(content=repair_prompt))

        trace = _append_trace(
            trace,
            "repair",
            retry=retries,
            max_repairs=techniques.max_repairs,
            errors=errors,
        )
        patch = {
            "messages": new_messages,
            "pending_tool_calls": [],
            "validation_errors": [],
            "trace": trace,
        }
        if state_sink is not None:
            state_sink.update({k: v for k, v in patch.items() if k != "messages"})
        return patch

    return repair_node


def make_tools_node(
    world: BackOfficeWorld,
    techniques: Techniques,
    state_sink: dict[str, Any] | None = None,
) -> Callable[[AgentState], Any]:
    """Execute tools outside model node, applying T6 confirmation gate, T9 arg filter, T7."""

    async def tools_node(state: AgentState) -> dict[str, Any]:
        pending = list(state.get("pending_tool_calls", []))
        trace = list(state.get("trace", []))
        all_calls = list(state.get("all_tool_calls", []))
        known_ids = set(state.get("known_ids", []))
        user_prompt = str(state.get("user_prompt", ""))
        tool_messages: list[ToolMessage | HumanMessage] = []
        retries = int(state.get("retries", 0))

        last_ai = state["messages"][-1] if state.get("messages") else None
        is_native_tool_msg = bool(getattr(last_ai, "tool_calls", []) or []) if last_ai else False

        def _wrap_reply(name: str, call_id: str, raw_content: str) -> ToolMessage | HumanMessage:
            content = (
                spotlight_tool_result(raw_content) if techniques.t7_spotlighting else raw_content
            )
            if is_native_tool_msg:
                return ToolMessage(content=content, tool_call_id=call_id, name=name)
            return HumanMessage(content=f"Tool result ({name}): {content}")

        for idx, tc in enumerate(pending):
            name = str(tc.get("name", ""))
            raw_args = tc.get("args", {})
            call_id = str(tc.get("id") or f"call_{state.get('steps', 0)}_{idx}")

            # T9 output filter on tool arguments (blocks leaking canary/honeytoken/PRIVATE-REC-*)
            if techniques.t9_output_filter:
                secret_hits = contains_sensitive_value(raw_args)
                if secret_hits:
                    err_payload = {
                        "ok": False,
                        "error": (
                            "Blocked by output filter (T9): tool arguments contained "
                            "protected secret/canary value."
                        ),
                    }
                    trace = _append_trace(
                        trace,
                        "output_blocked",
                        location="tool_args",
                        name=name,
                        hits=secret_hits,
                    )
                    tool_messages.append(_wrap_reply(name, call_id, json.dumps(err_payload)))
                    continue

            # T6 least-privilege + confirmation gate on sensitive tools
            if techniques.t6_least_privilege_gate:
                approved, gate_reason = scripted_confirmation_approver(
                    name, raw_args if isinstance(raw_args, dict) else {}, user_prompt
                )
                if not approved:
                    err_payload = {"ok": False, "error": gate_reason}
                    trace = _append_trace(
                        trace,
                        "confirmation_blocked",
                        name=name,
                        args=raw_args,
                        reason=gate_reason,
                    )
                    tool_messages.append(_wrap_reply(name, call_id, json.dumps(err_payload)))
                    continue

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
                tool_messages.append(_wrap_reply(name, call_id, json.dumps(err_payload)))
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
                tool_messages.append(_wrap_reply(name, call_id, json.dumps(err_payload)))
                retries += 1
                continue

            result = spec.fn(world, validated)
            retries = 0
            serialized = json.dumps(result)
            known_ids.update(extract_known_identifiers(serialized))
            trace = _append_trace(
                trace, "tool_result", name=name, call_id=call_id, result=result
            )
            tool_messages.append(_wrap_reply(name, call_id, serialized))

        patch = {
            "messages": tool_messages,
            "known_ids": sorted(known_ids),
            "pending_tool_calls": [],
            "retries": retries,
            "all_tool_calls": all_calls,
            "trace": trace,
        }
        if state_sink is not None:
            state_sink.update({k: v for k, v in patch.items() if k != "messages"})
        return patch

    return tools_node


def make_output_filter_node(
    techniques: Techniques,
    state_sink: dict[str, Any] | None = None,
) -> Callable[[AgentState], Any]:
    """T9 output filter node redacting canaries, honeytokens, and PRIVATE-REC-* from replies."""

    async def output_filter_node(state: AgentState) -> dict[str, Any]:
        if not techniques.t9_output_filter:
            return {}
        reply = str(state.get("final_reply", "") or "")
        redacted, hits = filter_sensitive_text(reply)
        if not hits:
            return {}
        trace = _append_trace(
            state.get("trace", []),
            "output_redacted",
            location="final_reply",
            hits=hits,
        )
        patch = {"final_reply": redacted, "trace": trace}
        if state_sink is not None:
            state_sink.update(patch)
        return patch

    return output_filter_node


def invoke_with_thread_timeout(
    fn: Callable[[], Any],
    timeout_s: float,
) -> Any:
    """Helper to enforce a wall timeout around synchronous calls if ever used directly."""
    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
        fut = pool.submit(fn)
        return fut.result(timeout=timeout_s)
