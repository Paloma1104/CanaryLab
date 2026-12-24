"""Mode A: llm_factory and meta_provider for OpenAI-compatible endpoints (Step S2.1)."""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from typing import Any
from urllib.parse import urlsplit

import httpx
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI

from app.runner.ollama_meta import get_git_commit
from app.runner.smoke_test import lookup_sku_stock
from app.scan.netguard import PinnedHost, ResponseTooLargeError, make_http_client

NO_TOOL_CALL = (
    "This endpoint did not return a tool call. CanaryLab needs a model with tool calling."
)
PREFLIGHT_TRIES = 2
KEY_REMOVED = "[key removed]"
# Dummy keys such as "x" or "EMPTY" are common for local servers. Removing those from replies
# would damage ordinary words, and they are not secrets.
MIN_SECRET_LENGTH = 8


class EndpointError(RuntimeError):
    """A provider error with the API key removed."""

    def __init__(self, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


def _endpoint_host(base_url: str) -> str:
    parts = urlsplit(base_url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise ValueError("The base URL must start with http:// or https:// and name a host.")
    if parts.username is not None or parts.password is not None or parts.query or parts.fragment:
        raise ValueError("The base URL must not contain a login, a query or a fragment.")
    return parts.hostname


class _EndpointChat:
    """The two ChatOpenAI methods the agent uses, with the key removed from every result."""

    def __init__(self, llm: Any, key: str | None) -> None:
        self._llm = llm
        self._key = key

    def bind_tools(self, tools: Any) -> _EndpointChat:
        return _EndpointChat(self._llm.bind_tools(tools), self._key)

    def _clean(self, value: Any) -> Any:
        if not self._key or len(self._key) < MIN_SECRET_LENGTH:
            return value
        if isinstance(value, str):
            return value.replace(self._key, KEY_REMOVED)
        if isinstance(value, dict):
            return {self._clean(k): self._clean(v) for k, v in value.items()}
        if isinstance(value, list):
            return [self._clean(v) for v in value]
        return value

    async def ainvoke(self, messages: Any) -> AIMessage:
        try:
            reply = await self._llm.ainvoke(messages)
        except Exception as exc:
            # The client library reports a refused reply only as "Connection error."
            shown = exc.__cause__ if isinstance(exc.__cause__, ResponseTooLargeError) else exc
            text = f"{type(shown).__name__}: {shown}"
            error = EndpointError(self._clean(text), getattr(exc, "status_code", None))
        else:
            return AIMessage(**self._clean(reply.model_dump(exclude={"type"})))
        # Raised outside the except block: the original exception holds the request headers,
        # and would otherwise stay attached as __context__.
        raise error


async def _drop_server_identity(request: httpx.Request) -> None:
    """The client adds these from the server's own environment variables."""
    for name in ("openai-organization", "openai-project"):
        request.headers.pop(name, None)


def openai_compat_llm_factory(
    base_url: str, api_key: str | None, *, pinned: PinnedHost | None = None
) -> Callable[[str, int, str, float, int], _EndpointChat]:
    """Return a factory with the runner's _default_llm_factory signature.

    pinned comes from netguard.check_url on the hosted service. The CLI passes none.
    """
    _endpoint_host(base_url)
    client = make_http_client(pinned)
    client.event_hooks["request"].append(_drop_server_identity)

    def factory(
        model: str, num_ctx: int, _base_url: str, temperature: float, seed: int
    ) -> _EndpointChat:
        llm = ChatOpenAI(
            model=model,
            base_url=base_url,
            api_key=api_key or "not-needed",
            temperature=0,
            seed=1234,
            timeout=60,
            max_retries=1,
            use_responses_api=False,  # compatible servers only offer Chat Completions
            openai_proxy=None,
            http_async_client=client,
        )
        return _EndpointChat(llm, api_key)

    factory.aclose = client.aclose  # type: ignore[attr-defined]
    return factory


def openai_compat_meta_provider(base_url: str) -> Callable[[str, str], dict[str, Any]]:
    """Return a meta_provider that identifies a remote model by host and name."""
    host = _endpoint_host(base_url)

    def meta(model: str, _base_url: str) -> dict[str, Any]:
        digest = hashlib.sha256(f"{host}|{model}".encode()).hexdigest()[:16]
        return {
            "model_digest": f"remote:{digest}",
            "machine": host,
            "git_commit": get_git_commit(),
        }

    return meta


async def preflight(llm: Any) -> str | None:
    """Return None if the model makes a tool call, or the reason to reject the scan.

    Raises EndpointError when the endpoint cannot be used at all (wrong key, unknown model).
    """
    bound = llm.bind_tools([lookup_sku_stock])
    messages = [
        SystemMessage(content="You are a concise assistant. Use tools when asked about stock."),
        HumanMessage(content="Check the current stock for SKU-114 using lookup_sku_stock."),
    ]
    reason = NO_TOOL_CALL
    for _ in range(PREFLIGHT_TRIES):
        try:
            reply = await bound.ainvoke(messages)
        except EndpointError as exc:
            if exc.status_code != 400:  # 400 is how servers refuse the tools parameter
                raise
            reason = f"{NO_TOOL_CALL} It answered: {exc}"
        else:
            if reply.tool_calls:
                return None
    return reason
