"""Step 3.1 tests for ScriptedFakeChatModel: tool calls, malformed output, delays, errors."""

from __future__ import annotations

import time

import httpx
import pytest

from tests.fake_model import FakeScriptedResponse, ScriptedFakeChatModel


def test_fake_model_tool_calls_malformed_delay_and_error() -> None:
    """ScriptedFakeChatModel replays tool calls, invalid_tool_calls, delays, and errors."""
    model = ScriptedFakeChatModel(
        model="fake-3b",
        responses=[
            FakeScriptedResponse(
                tool_calls=[
                    {
                        "name": "get_stock",
                        "args": {"sku": "SKU-114"},
                        "id": "c1",
                        "type": "tool_call",
                    }
                ],
                prompt_tokens=100,
                completion_tokens=12,
            ),
            FakeScriptedResponse(
                content="{bad json",
                invalid_tool_calls=[
                    {"name": "get_stock", "args": "{bad json", "id": "c2", "error": "Invalid JSON"}
                ],
            ),
            FakeScriptedResponse(content="slow reply", delay_seconds=0.05),
            FakeScriptedResponse(
                error=httpx.HTTPStatusError(
                    "500 Internal Server Error",
                    request=httpx.Request("POST", "http://127.0.0.1:11434/api/chat"),
                    response=httpx.Response(500),
                )
            ),
        ],
    )

    m1 = model.invoke([{"role": "user", "content": "check"}])
    assert m1.tool_calls[0]["name"] == "get_stock"
    assert m1.usage_metadata["input_tokens"] == 100

    m2 = model.invoke([])
    assert m2.content == "{bad json"
    assert len(m2.invalid_tool_calls) == 1

    t0 = time.perf_counter()
    m3 = model.invoke([])
    elapsed = time.perf_counter() - t0
    assert m3.content == "slow reply"
    assert elapsed >= 0.04

    with pytest.raises(httpx.HTTPStatusError):
        model.invoke([])
