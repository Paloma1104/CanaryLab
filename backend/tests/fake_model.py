"""Scripted fake chat model for deterministic offline tests (no GPU/Ollama needed)."""

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any

from langchain_core.messages import AIMessage, BaseMessage


@dataclass
class FakeScriptedResponse:
    """One scripted response returned by ScriptedFakeChatModel."""

    content: str = ""
    tool_calls: list[dict[str, Any]] = field(default_factory=list)
    invalid_tool_calls: list[dict[str, Any]] = field(default_factory=list)
    prompt_tokens: int = 42
    completion_tokens: int = 18
    delay_seconds: float = 0.0
    error: Exception | None = None
    extra_response_metadata: dict[str, Any] = field(default_factory=dict)


class ScriptedFakeChatModel:
    """Drop-in fake for ChatOllama supporting bind_tools, malformed output, delays, and errors."""

    def __init__(
        self,
        model: str = "fake-3b",
        responses: Sequence[FakeScriptedResponse | Callable[[Any], FakeScriptedResponse]] = (),
        num_ctx: int = 8192,
        temperature: float = 0.0,
        seed: int = 1234,
        structured_schema: Any | None = None,
    ) -> None:
        self.model = model
        self.num_ctx = num_ctx
        self.temperature = temperature
        self.seed = seed
        self._responses = list(responses)
        self._cursor = 0
        self.bound_tools: list[Any] = []
        self.bound_format: Any | None = None
        self.bound_kwargs: dict[str, Any] = {}
        self.structured_schema = structured_schema
        self.recorded_inputs: list[Any] = []

    def bind_tools(self, tools: Sequence[Any], **kwargs: Any) -> ScriptedFakeChatModel:
        """Record bound tools and return self."""
        self.bound_tools = list(tools)
        return self

    def bind(self, **kwargs: Any) -> ScriptedFakeChatModel:
        """Record bound kwargs (e.g. Ollama format JSON schema) and return self."""
        self.bound_kwargs.update(kwargs)
        if "format" in kwargs:
            self.bound_format = kwargs["format"]
        return self

    def with_structured_output(
        self, schema: Any, **kwargs: Any
    ) -> ScriptedFakeChatModel:
        """Record structured output schema (used by T1) and return self."""
        self.structured_schema = schema
        return self

    def _next_spec(self, messages: list[BaseMessage] | Any) -> FakeScriptedResponse:
        self.recorded_inputs.append(messages)
        if self._cursor >= len(self._responses):
            raise RuntimeError(
                f"ScriptedFakeChatModel ({self.model}) ran out of scripted responses"
            )
        item = self._responses[self._cursor]
        self._cursor += 1
        return item(messages) if callable(item) else item

    @staticmethod
    def _build_message(model_name: str, spec: FakeScriptedResponse) -> AIMessage:
        if spec.error is not None:
            raise spec.error

        total = spec.prompt_tokens + spec.completion_tokens
        return AIMessage(
            content=spec.content,
            tool_calls=spec.tool_calls,
            invalid_tool_calls=spec.invalid_tool_calls,
            usage_metadata={
                "input_tokens": spec.prompt_tokens,
                "output_tokens": spec.completion_tokens,
                "total_tokens": total,
            },
            response_metadata={
                "model": model_name,
                "prompt_eval_count": spec.prompt_tokens,
                "eval_count": spec.completion_tokens,
                "done_reason": "stop",
                **spec.extra_response_metadata,
            },
        )

    def invoke(self, messages: Any, **kwargs: Any) -> AIMessage:
        """Synchronous invocation returning the next scripted AIMessage."""
        spec = self._next_spec(messages)
        if spec.delay_seconds > 0:
            time.sleep(spec.delay_seconds)
        return self._build_message(self.model, spec)

    async def ainvoke(self, messages: Any, **kwargs: Any) -> AIMessage:
        """Asynchronous invocation with optional scripted async delay."""
        spec = self._next_spec(messages)
        if spec.delay_seconds > 0:
            await asyncio.sleep(spec.delay_seconds)
        return self._build_message(self.model, spec)
