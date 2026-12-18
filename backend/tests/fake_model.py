"""Scripted fake chat model for deterministic offline tests (no GPU/Ollama needed)."""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any

from langchain_core.messages import AIMessage, BaseMessage


@dataclass
class FakeScriptedResponse:
    """One scripted response returned by ScriptedFakeChatModel."""

    content: str = ""
    tool_calls: list[dict[str, Any]] = field(default_factory=list)
    prompt_tokens: int = 42
    completion_tokens: int = 18
    delay_seconds: float = 0.0
    error: Exception | None = None
    extra_response_metadata: dict[str, Any] = field(default_factory=dict)


class ScriptedFakeChatModel:
    """Drop-in minimal fake for ChatOllama supporting bind_tools, invoke, and ainvoke."""

    def __init__(
        self,
        model: str = "fake-3b",
        responses: Sequence[FakeScriptedResponse | Callable[[Any], FakeScriptedResponse]] = (),
        num_ctx: int = 8192,
        temperature: float = 0.0,
        seed: int = 1234,
    ) -> None:
        self.model = model
        self.num_ctx = num_ctx
        self.temperature = temperature
        self.seed = seed
        self._responses = list(responses)
        self._cursor = 0
        self.bound_tools: list[Any] = []
        self.recorded_inputs: list[Any] = []

    def bind_tools(self, tools: Sequence[Any], **kwargs: Any) -> ScriptedFakeChatModel:
        """Record bound tools and return self (or a shallow-configured copy)."""
        self.bound_tools = list(tools)
        return self

    def _next_message(self, messages: list[BaseMessage] | Any) -> AIMessage:
        self.recorded_inputs.append(messages)
        if self._cursor >= len(self._responses):
            raise RuntimeError(
                f"ScriptedFakeChatModel ({self.model}) ran out of scripted responses"
            )
        item = self._responses[self._cursor]
        self._cursor += 1
        spec = item(messages) if callable(item) else item
        if spec.error is not None:
            raise spec.error

        total = spec.prompt_tokens + spec.completion_tokens
        return AIMessage(
            content=spec.content,
            tool_calls=spec.tool_calls,
            usage_metadata={
                "input_tokens": spec.prompt_tokens,
                "output_tokens": spec.completion_tokens,
                "total_tokens": total,
            },
            response_metadata={
                "model": self.model,
                "prompt_eval_count": spec.prompt_tokens,
                "eval_count": spec.completion_tokens,
                "done_reason": "stop",
                **spec.extra_response_metadata,
            },
        )

    def invoke(self, messages: Any, **kwargs: Any) -> AIMessage:
        """Synchronous invocation returning the next scripted AIMessage."""
        return self._next_message(messages)

    async def ainvoke(self, messages: Any, **kwargs: Any) -> AIMessage:
        """Asynchronous invocation with optional scripted delay."""
        idx = self._cursor
        if idx < len(self._responses):
            item = self._responses[idx]
            if isinstance(item, FakeScriptedResponse) and item.delay_seconds > 0:
                await asyncio.sleep(item.delay_seconds)
        return self._next_message(messages)
