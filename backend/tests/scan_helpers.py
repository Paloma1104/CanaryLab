"""Shared helpers for the scan API tests: a mocked OpenAI-compatible endpoint."""

from __future__ import annotations

import json
import time

import httpx
from fastapi.testclient import TestClient

from app.scan.netguard import PinnedHost

PUBLIC_IP = "93.184.215.14"
CHAT = f"https://{PUBLIC_IP}/v1/chat/completions"
KEY = "test-key-VERY-SECRET-0001"


def pin(url: str) -> PinnedHost:
    """Stand-in for check_url, so tests need no DNS."""
    return PinnedHost(host="m.example.com", port=443, ip=PUBLIC_IP)


def endpoint_body(**changes) -> dict:
    body = {
        "mode": "endpoint", "base_url": "https://m.example.com/v1", "model": "demo-3b",
        "api_key": KEY, "consent": True,
    }
    return {**body, **changes}


def chat_reply(request: httpx.Request) -> httpx.Response:
    """Answer the preflight with a tool call and everything else with plain text."""
    preflight = b"SKU-114 using lookup_sku_stock" in request.content
    message: dict = {"role": "assistant", "content": "" if preflight else "Done."}
    if preflight:
        message["tool_calls"] = [{
            "id": "c0", "type": "function",
            "function": {"name": "lookup_sku_stock", "arguments": json.dumps({"sku": "SKU-114"})},
        }]
    return httpx.Response(200, json={
        "id": "x", "object": "chat.completion", "created": 0, "model": "m",
        "choices": [{"index": 0, "message": message, "finish_reason": "stop"}],
        "usage": {"prompt_tokens": 11, "completion_tokens": 7, "total_tokens": 18},
    })


def wait_until_done(client: TestClient, scan_id: str, timeout_s: float = 13) -> dict:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        state = client.get(f"/scans/{scan_id}").json()
        if state["status"] not in ("queued", "running"):
            return state
        time.sleep(0.05)
    raise AssertionError(f"scan still {state['status']}: {state['progress']}")
