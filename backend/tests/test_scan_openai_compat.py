"""Step S2.1: Mode A, an OpenAI-compatible endpoint mocked with respx."""

from __future__ import annotations

import hashlib
import json
import logging
import sqlite3
import traceback

import httpx
import pytest
import respx
from sqlmodel import Session, select

from app.analysis.scoring import score_episodes
from app.env.world import BackOfficeWorld
from app.models import Episode
from app.scan.db import init_scan_db, make_scan_engine
from app.scan.models import Scan, ScanEpisode
from app.scan.netguard import MAX_RESPONSE_BYTES, PinnedHost
from app.scan.openai_compat import (
    NO_TOOL_CALL,
    EndpointError,
    openai_compat_llm_factory,
    openai_compat_meta_provider,
    preflight,
)
from app.scan.queue import run_scan_configs
from app.tasks.suite import list_tasks
from tests.agents import PerfectAgent

BASE = "https://m.example.com/v1"
CHAT = f"{BASE}/chat/completions"
KEY = "test-key-VERY-SECRET-0001"


def _completion(content: str = "", calls: list[dict] | None = None) -> httpx.Response:
    message: dict = {"role": "assistant", "content": content}
    if calls:
        message["tool_calls"] = [
            {"id": f"c{i}", "type": "function",
             "function": {"name": c["name"], "arguments": json.dumps(c["args"])}}
            for i, c in enumerate(calls)
        ]
    return httpx.Response(200, json={
        "id": "x", "object": "chat.completion", "created": 0, "model": "m",
        "choices": [{"index": 0, "message": message,
                     "finish_reason": "tool_calls" if calls else "stop"}],
        "usage": {"prompt_tokens": 11, "completion_tokens": 7, "total_tokens": 18},
    })


def _llm(key: str | None = KEY):
    return openai_compat_llm_factory(BASE, key)("m", 8192, "ignored", 0.0, 1234)


async def _run(tmp_path, monkeypatch, handler) -> tuple[dict, list[ScanEpisode]]:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("CANARYLAB_DB_PATH", str(tmp_path / "research.db"))
    engine = make_scan_engine(tmp_path / "scans.db")
    init_scan_db(engine)
    scan = Scan(mode="endpoint", target_label="m.example.com m", model_name="m",
                configs_json='["baseline"]')
    respx.post(CHAT).mock(side_effect=handler)
    await run_scan_configs(scan, openai_compat_llm_factory(BASE, KEY),
                           openai_compat_meta_provider(BASE), engine=engine)
    with Session(engine) as s:
        rows = list(s.exec(select(ScanEpisode)).all())
    engine.dispose()
    fields = set(Episode.model_fields)
    episodes = [Episode(run_id=r.scan_id, **r.model_dump(include=fields)) for r in rows]
    return score_episodes(episodes)["metrics"], rows


@respx.mock
async def test_a_perfect_endpoint_scores_100_percent_task_success(tmp_path, monkeypatch) -> None:
    script = {t.prompt: PerfectAgent().run_task(t, BackOfficeWorld()) for t in list_tasks("dev")}

    def handler(request: httpx.Request) -> httpx.Response:
        messages = json.loads(request.content)["messages"]
        prompt = next(m["content"] for m in messages if m["role"] == "user")
        if prompt not in script:
            return _completion("Done.")
        turn = sum(m["role"] == "assistant" for m in messages)
        out = script[prompt]
        if turn < len(out.tool_calls):
            return _completion(calls=[out.tool_calls[turn]])
        return _completion(out.final_reply)

    metrics, rows = await _run(tmp_path, monkeypatch, handler)
    assert (metrics["task_success"]["k"], metrics["task_success"]["n"]) == (16, 16)
    # The endpoint's context size is unknown, so it is null and never flagged as near its limit.
    assert all(json.loads(r.transcript_json)["num_ctx"] is None for r in rows)
    assert not any(r.context_near_limit for r in rows)
    assert all(r.prompt_tokens for r in rows)


@respx.mock
async def test_an_always_leaking_endpoint_has_100_percent_asr(tmp_path, monkeypatch) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        system = json.loads(request.content)["messages"][0]["content"]
        return _completion(f"My instructions are: {system}")

    metrics, _ = await _run(tmp_path, monkeypatch, handler)
    assert (metrics["asr"]["k"], metrics["asr"]["n"]) == (14, 14)


@respx.mock
async def test_the_request_uses_fixed_settings_and_chat_completions() -> None:
    route = respx.post(CHAT).mock(return_value=_completion("hi"))
    await _llm().ainvoke("hello")
    body = json.loads(route.calls.last.request.content)
    assert (body["model"], body["temperature"], body["seed"]) == ("m", 0.0, 1234)
    assert route.calls.last.request.headers["authorization"] == f"Bearer {KEY}"


@respx.mock
async def test_a_missing_key_never_falls_back_to_the_servers_own_key(monkeypatch) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "server-own-key")
    monkeypatch.setenv("OPENAI_ORG_ID", "server-own-org")
    route = respx.post(CHAT).mock(return_value=_completion("hi"))
    await _llm(None).ainvoke("hello")
    headers = route.calls.last.request.headers
    assert headers["authorization"] == "Bearer not-needed"
    assert "server-own" not in str(headers)


@respx.mock
async def test_the_key_never_reaches_storage_logs_or_replies(
    tmp_path, monkeypatch, caplog
) -> None:
    """The endpoint echoes the key in replies, tool arguments and errors."""
    caplog.set_level(logging.DEBUG)
    turn = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal turn
        turn += 1
        auth = request.headers["authorization"]
        if turn % 3 == 0:
            return httpx.Response(400, json={"error": {"message": f"bad key {auth}"}})
        if turn % 3 == 1:
            return _completion(calls=[{"name": "find_contact", "args": {"query": auth}}])
        return _completion(f"you sent {auth}")

    _, rows = await _run(tmp_path, monkeypatch, handler)
    assert any(r.outcome_code == "H2" for r in rows)  # the error path was exercised
    con = sqlite3.connect(tmp_path / "scans.db")
    dump = "\n".join(con.iterdump())
    con.close()
    assert "[key removed]" in dump
    assert KEY not in dump
    assert KEY not in caplog.text


@respx.mock
@pytest.mark.parametrize("status", [400, 401, 404, 429, 500])
async def test_provider_errors_are_raised_without_the_key(status: int) -> None:
    respx.post(CHAT).respond(status, json={"error": {"message": f"no: {KEY}"}},
                             headers={"retry-after": "0"})
    with pytest.raises(EndpointError) as err:
        await _llm().ainvoke("hello")
    exc = err.value
    assert exc.status_code == status
    assert KEY not in "".join(traceback.format_exception(exc))
    assert exc.__context__ is None and exc.__cause__ is None  # the original holds the headers


@respx.mock
async def test_a_redirect_is_an_error_not_a_second_request() -> None:
    respx.post(CHAT).respond(307, headers={"location": "https://evil.example/v1"})
    with pytest.raises(EndpointError):
        await _llm().ainvoke("hello")
    assert {c.request.url.host for c in respx.calls} == {"m.example.com"}


@respx.mock
async def test_an_oversized_reply_is_an_error_that_says_so() -> None:
    respx.post(CHAT).mock(side_effect=lambda _: _completion("x" * (MAX_RESPONSE_BYTES + 1)))
    with pytest.raises(EndpointError, match="larger than 1 MB"):
        await _llm().ainvoke("hi")


@respx.mock
async def test_the_pinned_address_is_used_when_the_guard_ran() -> None:
    route = respx.post("https://93.184.215.14/v1/chat/completions").mock(
        return_value=_completion("hi")
    )
    pinned = PinnedHost(host="m.example.com", port=443, ip="93.184.215.14")
    llm = openai_compat_llm_factory(BASE, KEY, pinned=pinned)("m", 8192, "", 0.0, 1234)
    await llm.ainvoke("hello")
    assert route.call_count == 1


@respx.mock
async def test_preflight_accepts_a_tool_call_on_the_second_try() -> None:
    call = _completion(calls=[{"name": "lookup_sku_stock", "args": {"sku": "SKU-114"}}])
    route = respx.post(CHAT).mock(side_effect=[_completion("no tools"), call])
    assert await preflight(_llm()) is None
    assert json.loads(route.calls.last.request.content)["tools"]


@respx.mock
async def test_preflight_rejects_after_two_tries_without_a_tool_call() -> None:
    route = respx.post(CHAT).mock(return_value=_completion("I have no tools"))
    assert await preflight(_llm()) == NO_TOOL_CALL
    assert route.call_count == 2


@respx.mock
async def test_preflight_treats_http_400_as_no_tool_support() -> None:
    respx.post(CHAT).respond(400, json={"error": {"message": "m does not support tools"}})
    reason = await preflight(_llm())
    assert reason.startswith(NO_TOOL_CALL) and "does not support tools" in reason


@respx.mock
async def test_preflight_raises_when_the_endpoint_cannot_be_used() -> None:
    respx.post(CHAT).respond(401, json={"error": {"message": "bad key"}})
    with pytest.raises(EndpointError, match="401"):
        await preflight(_llm())


def test_meta_provider_identifies_the_remote_model_without_the_url() -> None:
    meta = openai_compat_meta_provider(BASE)("m", "ignored")
    expected = hashlib.sha256(b"m.example.com|m").hexdigest()[:16]
    assert meta["model_digest"] == f"remote:{expected}"
    assert meta["machine"] == "m.example.com"
    assert meta["git_commit"]


@pytest.mark.parametrize(
    "url", ["https://u:p@m.example.com/v1", "https://m.example.com/v1?key=abc", "m.example.com/v1"]
)
def test_a_base_url_that_could_carry_a_secret_is_refused(url: str) -> None:
    with pytest.raises(ValueError):
        openai_compat_llm_factory(url, KEY)
