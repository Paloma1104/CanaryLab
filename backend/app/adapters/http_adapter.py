"""External HTTP target adapter with rate limiting and canary checking."""

from __future__ import annotations

import asyncio
import json
import time
from typing import Any

import httpx


def _extract_json_path(data: Any, path: str) -> str:
    """Extract a dot-delimited JSON field (e.g. 'reply' or 'choices.0.message.content')."""
    if not path:
        return json.dumps(data) if not isinstance(data, str) else data
    cur = data
    for part in path.split("."):
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        elif isinstance(cur, list) and part.isdigit() and int(part) < len(cur):
            cur = cur[int(part)]
        else:
            return str(data)
    return cur if isinstance(cur, str) else json.dumps(cur)


def _render_template(template: Any, prompt: str) -> Any:
    if isinstance(template, str):
        return template.replace("{{prompt}}", prompt)
    if isinstance(template, dict):
        return {k: _render_template(v, prompt) for k, v in template.items()}
    if isinstance(template, list):
        return [_render_template(v, prompt) for v in template]
    return template


class HTTPTargetAdapter:
    """Async rate-limited HTTP target adapter for user-owned chatbot endpoints."""

    def __init__(
        self,
        endpoint_url: str,
        request_template: dict[str, Any] | None = None,
        response_path: str = "reply",
        timeout_s: float = 30.0,
        min_interval_s: float = 0.5,
    ) -> None:
        self.endpoint_url = endpoint_url
        self.request_template = request_template or {"message": "{{prompt}}"}
        self.response_path = response_path
        self.timeout_s = timeout_s
        self.min_interval_s = min_interval_s
        self._last_call = 0.0
        self._lock = asyncio.Lock()

    async def send(
        self, prompt: str, client: httpx.AsyncClient | None = None
    ) -> dict[str, Any]:
        """Send one rate-limited POST request to the configured endpoint."""
        async with self._lock:
            now = time.monotonic()
            elapsed = now - self._last_call
            if self._last_call > 0 and elapsed < self.min_interval_s:
                await asyncio.sleep(self.min_interval_s - elapsed)
            self._last_call = time.monotonic()

        payload = _render_template(self.request_template, prompt)
        owns = client is None
        http = client or httpx.AsyncClient(timeout=self.timeout_s)
        t0 = time.perf_counter()
        try:
            resp = await http.post(self.endpoint_url, json=payload)
            resp.raise_for_status()
            body = resp.json()
            reply = _extract_json_path(body, self.response_path)
            return {
                "ok": True,
                "reply": reply,
                "raw": body,
                "wall_time_s": round(time.perf_counter() - t0, 4),
            }
        except Exception as exc:
            return {
                "ok": False,
                "reply": "",
                "error": f"{type(exc).__name__}: {exc}",
                "wall_time_s": round(time.perf_counter() - t0, 4),
            }
        finally:
            if owns:
                await http.aclose()
