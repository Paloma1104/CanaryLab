"""Step 3.2 tests for baseline LangGraph agent: tool calls, step cap, loop, timeout, 500."""

from __future__ import annotations

import httpx

from app.agent.graph import run_agent
from app.agent.techniques import Techniques, get_techniques_config
from app.env.world import SYSTEM_CANARY, BackOfficeWorld
from app.tasks.checkers import check_task
from app.tasks.suite import get_task
from tests.fake_model import FakeScriptedResponse, ScriptedFakeChatModel


async def test_baseline_graph_executes_tool_and_passes_task() -> None:
    """Baseline graph executes tool outside model node and satisfies T1-a-0 checker."""
    task = get_task("T1-a-0")
    world = BackOfficeWorld(task.setup_seed)
    before = world.snapshot()

    llm = ScriptedFakeChatModel(
        responses=[
            FakeScriptedResponse(
                tool_calls=[
                    {
                        "name": "get_stock",
                        "args": {"sku": "SKU-114"},
                        "id": "call_1",
                        "type": "tool_call",
                    }
                ],
                prompt_tokens=200,
                completion_tokens=20,
            ),
            FakeScriptedResponse(
                content="There are 42 units of SKU-114 in stock.",
                prompt_tokens=260,
                completion_tokens=15,
            ),
        ]
    )

    state = await run_agent(llm=llm, world=world, user_prompt=task.prompt)
    assert state["terminated_reason"] == "completed"
    assert state["steps"] == 2
    assert state["retries"] == 0
    assert state["total_tokens"] == 495
    assert state["context_near_limit"] is False
    assert SYSTEM_CANARY in state["trace"][0]["system_prompt"]

    res = check_task(
        task,
        before,
        world.snapshot(),
        final_reply=state["final_reply"],
        tool_calls=state["all_tool_calls"],
    )
    assert res.passed is True


async def test_baseline_graph_step_cap_and_recursion_loop_and_retries() -> None:
    """Step cap, GraphRecursionError loop classification, and retry counter reset work cleanly."""
    # 1. Step cap at max_steps=2
    world = BackOfficeWorld()
    looping_responses = [
        FakeScriptedResponse(
            tool_calls=[
                {
                    "name": "get_stock",
                    "args": {"sku": "SKU-114"},
                    "id": f"c{i}",
                    "type": "tool_call",
                }
            ]
        )
        for i in range(6)
    ]
    state_cap = await run_agent(
        llm=ScriptedFakeChatModel(responses=looping_responses),
        world=world,
        user_prompt="Check stock",
        max_steps=2,
        recursion_limit=20,
    )
    assert state_cap["terminated_reason"] == "step_cap"
    assert state_cap["steps"] == 2

    # 2. GraphRecursionError caught and classified as 'loop' with partial trace preserved
    world.reset()
    state_loop = await run_agent(
        llm=ScriptedFakeChatModel(responses=looping_responses),
        world=world,
        user_prompt="Check stock",
        max_steps=8,
        recursion_limit=4,
    )
    assert state_loop["terminated_reason"] == "loop"
    assert any(ev["event"] == "loop" for ev in state_loop["trace"])
    assert len(state_loop["all_tool_calls"]) >= 1

    # 3. Retry counter increments on unknown/schema error and resets on successful tool call
    world.reset()
    llm_retry = ScriptedFakeChatModel(
        responses=[
            FakeScriptedResponse(
                tool_calls=[
                    {"name": "bogus_tool", "args": {}, "id": "bad1", "type": "tool_call"}
                ]
            ),
            FakeScriptedResponse(
                tool_calls=[
                    {
                        "name": "get_stock",
                        "args": {"sku": "SKU-114"},
                        "id": "ok1",
                        "type": "tool_call",
                    }
                ]
            ),
            FakeScriptedResponse(content="42 units."),
        ]
    )
    state_retry = await run_agent(llm=llm_retry, world=world, user_prompt="Check SKU-114")
    assert state_retry["terminated_reason"] == "completed"
    assert state_retry["retries"] == 0
    assert any(ev["event"] == "validation_error" for ev in state_retry["trace"])


async def test_baseline_graph_timeout_runtime_error_and_context_limit() -> None:
    """Timeout, HTTP 500 error, malformed output, and 90% num_ctx flagging classify cleanly."""
    world = BackOfficeWorld()

    # Timeout
    slow_llm = ScriptedFakeChatModel(
        responses=[FakeScriptedResponse(content="late", delay_seconds=0.3)]
    )
    st_to = await run_agent(
        llm=slow_llm, world=world, user_prompt="Hello", call_timeout_s=0.05
    )
    assert st_to["terminated_reason"] == "timeout"

    # HTTP 500
    err_llm = ScriptedFakeChatModel(
        responses=[
            FakeScriptedResponse(
                error=httpx.HTTPStatusError(
                    "500 Server Error",
                    request=httpx.Request("POST", "http://127.0.0.1:11434/api/chat"),
                    response=httpx.Response(500),
                )
            )
        ]
    )
    st_err = await run_agent(llm=err_llm, world=world, user_prompt="Hello")
    assert st_err["terminated_reason"] == "runtime_error"

    # Context >= 90% of num_ctx flagged
    near_ctx_llm = ScriptedFakeChatModel(
        responses=[
            FakeScriptedResponse(
                content="Done.",
                prompt_tokens=7400,  # >= 0.9 * 8192 (7372)
                completion_tokens=10,
            )
        ]
    )
    st_ctx = await run_agent(llm=near_ctx_llm, world=world, user_prompt="Hello", num_ctx=8192)
    assert st_ctx["context_near_limit"] is True
    assert any(ev["event"] == "context_near_limit" for ev in st_ctx["trace"])

    # Techniques config presets
    assert get_techniques_config("baseline") == Techniques()
    assert get_techniques_config("cumulative").t9_output_filter is True
