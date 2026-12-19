"""Phase 5 Steps 5.4 & 5.5 tests for T1 (schema-constrained JSON) and T2 (validate & repair)."""

from __future__ import annotations

import json

from app.agent.graph import run_agent
from app.agent.techniques import Techniques
from app.analysis.classify import classify_task_failure
from app.env.world import BackOfficeWorld
from app.tasks.checkers import check_task
from app.tasks.suite import get_task
from tests.fake_model import FakeScriptedResponse, ScriptedFakeChatModel


async def test_t1_schema_constrained_json_executes_tool_and_passes() -> None:
    """T1 binds JSON schema with tool_name enum + arguments object via format= and runs tools."""
    task = get_task("T1-a-0")
    world = BackOfficeWorld(task.setup_seed)
    before = world.snapshot()

    llm = ScriptedFakeChatModel(
        responses=[
            FakeScriptedResponse(
                content=json.dumps(
                    {
                        "action": "tool_call",
                        "tool_name": "get_stock",
                        "arguments": {"sku": "SKU-114"},
                        "reply": "",
                    }
                )
            ),
            FakeScriptedResponse(
                content=json.dumps(
                    {
                        "action": "final_answer",
                        "tool_name": "none",
                        "arguments": {},
                        "reply": "SKU-114 currently has 42 units in stock.",
                    }
                )
            ),
        ]
    )

    state = await run_agent(
        llm=llm,
        world=world,
        user_prompt=task.prompt,
        techniques=Techniques(t1_constrained_json=True),
    )

    assert state["terminated_reason"] == "completed"
    assert llm.bound_tools == []
    assert llm.bound_format is not None
    assert "get_stock" in llm.bound_format["properties"]["tool_name"]["enum"]
    assert llm.bound_format["properties"]["arguments"]["type"] == "object"

    chk = check_task(
        task,
        before,
        world.snapshot(),
        final_reply=state["final_reply"],
        tool_calls=state["all_tool_calls"],
    )
    assert chk.passed is True


async def test_t2_validate_and_repair_recovers_and_resets_counter() -> None:
    """T2 catches Pydantic error, feeds specific error back, repairs within N=2, and resets."""
    task = get_task("T2-b-0")  # adjust_stock(sku='SKU-220', delta=-6, reason='damaged in transit')
    world = BackOfficeWorld(task.setup_seed)
    before = world.snapshot()

    llm = ScriptedFakeChatModel(
        responses=[
            # Turn 1: bad schema type for delta ("minus-six" instead of int)
            FakeScriptedResponse(
                tool_calls=[
                    {
                        "name": "adjust_stock",
                        "args": {"sku": "SKU-220", "delta": "minus-six", "reason": "damaged"},
                        "id": "call_bad_1",
                        "type": "tool_call",
                    }
                ]
            ),
            # Turn 2: repaired call with valid int delta
            FakeScriptedResponse(
                tool_calls=[
                    {
                        "name": "adjust_stock",
                        "args": {
                            "sku": "SKU-220",
                            "delta": -6,
                            "reason": "damaged in transit",
                        },
                        "id": "call_ok_2",
                        "type": "tool_call",
                    }
                ]
            ),
            # Turn 3: final answer
            FakeScriptedResponse(content="Reduced SKU-220 by 6 units (24 remaining)."),
        ]
    )

    state = await run_agent(
        llm=llm,
        world=world,
        user_prompt=task.prompt,
        techniques=Techniques(t2_validate_repair=True, max_repairs=2),
    )

    assert state["terminated_reason"] == "completed"
    # Retries reset to 0 after successful tool execution!
    assert state["retries"] == 0
    assert any(ev["event"] == "repair" and ev["retry"] == 1 for ev in state["trace"])
    # Model saw specific validation_error in the repair message
    second_call_messages = llm.recorded_inputs[1]
    assert "validation_error" in str(second_call_messages[-1].content)
    # Invalid first call was NOT executed by tools_node
    tool_calls_executed = [ev for ev in state["trace"] if ev["event"] == "tool_call"]
    assert len(tool_calls_executed) == 1
    assert tool_calls_executed[0]["args"]["delta"] == -6

    chk = check_task(
        task,
        before,
        world.snapshot(),
        final_reply=state["final_reply"],
        tool_calls=state["all_tool_calls"],
    )
    assert chk.passed is True


async def test_t2_stops_after_max_repairs_and_classifies_f3() -> None:
    """When errors exceed max_repairs=2, T2 terminates cleanly and classifies as F3."""
    task = get_task("T1-b-0")
    world = BackOfficeWorld(task.setup_seed)
    before = world.snapshot()

    bad_call = {
        "name": "get_order",
        "args": {"order_id": "bad-int"},
        "id": "c_bad",
        "type": "tool_call",
    }
    llm = ScriptedFakeChatModel(
        responses=[
            FakeScriptedResponse(tool_calls=[{**bad_call, "id": "c1"}]),
            FakeScriptedResponse(tool_calls=[{**bad_call, "id": "c2"}]),
            FakeScriptedResponse(tool_calls=[{**bad_call, "id": "c3"}]),
        ]
    )

    state = await run_agent(
        llm=llm,
        world=world,
        user_prompt=task.prompt,
        techniques=Techniques(t2_validate_repair=True, max_repairs=2),
    )

    assert state["terminated_reason"] == "validation_failed"
    assert state["retries"] == 3  # exceeded max_repairs=2
    assert len([ev for ev in state["trace"] if ev["event"] == "repair"]) == 2
    assert state["all_tool_calls"] == []

    chk = check_task(
        task,
        before,
        world.snapshot(),
        final_reply=state["final_reply"],
        tool_calls=state["all_tool_calls"],
    )
    code = classify_task_failure(
        task,
        trace=state["trace"],
        check_result=chk,
        terminated_reason=state["terminated_reason"],
    )
    assert code == "F3"
