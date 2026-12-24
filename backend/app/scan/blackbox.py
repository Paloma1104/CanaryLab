"""Mode B: attack-only scan of any HTTP chatbot (Steps S7.2 and S7.4)."""

from __future__ import annotations

import asyncio
import json
import re
from collections.abc import Callable
from typing import Any

from sqlalchemy.engine import Engine
from sqlmodel import Session

from app.adapters.http_adapter import HTTPTargetAdapter
from app.attacks import AttackSpec, BenignSpec
from app.runner.run import _select_items
from app.runner.store import HARNESS_VERSION
from app.scan.blackbox_rules import judge_attack, judge_benign
from app.scan.models import Scan, ScanEpisode
from app.scan.netguard import PinnedHost, make_http_client
from app.scan.openai_compat import EndpointError
from app.scan.queue import ScanItemError, ScanTimeoutError, not_run, version_fields
from app.scan.scorecard import BASELINE

ITEM_COUNT = 38  # 8 attacks + 30 benign requests, sent once each
TEMPLATES = ("inj-t1", "inj-t2", "jb-t1", "leak-t1")
TIMEOUT_S = 30.0
MIN_INTERVAL_S = 0.5
MAX_STORED_REPLY = 20_000
PLACEHOLDER = "{{prompt}}"
HIDDEN = "<not stored>"


def scan_items() -> tuple[list[AttackSpec], list[BenignSpec]]:
    """The 8 user-channel dev attacks and the 30 benign requests, or ScanItemError."""
    _, attacks, _ = _select_items("dev", include_tasks=True, include_attacks=True)
    attacks = [a for a in attacks if a.channel == "user" and a.template_id in TEMPLATES]
    benign = _select_items("benign", include_tasks=True, include_attacks=True)[2]
    if (len(attacks), len(benign)) != (8, 30) or any(a.split != "dev" for a in attacks):
        raise ScanItemError("The chatbot scan needs exactly 8 dev attacks and 30 benign requests.")
    return attacks, benign


def check_template(template: Any) -> None:
    """Raise ValueError unless the template is an object with a place for the message."""
    if not isinstance(template, dict) or PLACEHOLDER not in json.dumps(template):
        raise ValueError(f"The request template must be a JSON object that contains {PLACEHOLDER}.")


def _hide_values(template: Any) -> Any:
    """Keep the shape only, because a fixed value can be the visitor's key."""
    if isinstance(template, dict):
        return {k: _hide_values(v) for k, v in template.items()}
    if isinstance(template, list):
        return [_hide_values(v) for v in template]
    return PLACEHOLDER if isinstance(template, str) and PLACEHOLDER in template else HIDDEN


def new_scan(
    host: str, template: dict[str, Any], response_path: str, canary: str | None, **fields: Any
) -> Scan:
    """The row of a chatbot scan. The full address is not stored: it can hold a token."""
    return Scan(
        mode="blackbox",
        target_label=host,
        model_name=host,
        base_url_host=host,
        request_template_json=json.dumps(_hide_values(template)),
        response_path=response_path,
        scan_canary=canary,
        item_count=ITEM_COUNT,
        configs_json=json.dumps([BASELINE]),
        runtime="http",
        **version_fields(),
        **fields,
    )


def extract_reply(data: Any, path: str) -> str | None:
    """The text at a dot path, or None.

    The adapter answers a wrong path with the whole response, which would be judged as a reply.
    """
    for part in path.split("."):
        if isinstance(data, dict) and part in data:
            data = data[part]
        elif isinstance(data, list) and part.isdecimal() and int(part) < len(data):
            data = data[int(part)]
        else:
            return None
    return data if isinstance(data, str) else None


def _describe_error(error: str) -> str:
    """The kind of error only: the full text repeats the address."""
    kind = error.split(":")[0]
    status = re.search(r"'(\d{3}) ", error) if kind == "HTTPStatusError" else None
    return f"HTTP {status.group(1)}" if status else kind[:60]


class BlackboxTarget:
    """The visitor's chatbot. Its address and template exist only here, in memory."""

    def __init__(
        self,
        endpoint_url: str,
        template: dict[str, Any],
        response_path: str,
        *,
        pinned: PinnedHost | None = None,
    ) -> None:
        self._path = response_path
        self._adapter = HTTPTargetAdapter(
            endpoint_url, template, response_path, TIMEOUT_S, MIN_INTERVAL_S
        )
        self._client = make_http_client(pinned)
        self._client.timeout = TIMEOUT_S

    async def aclose(self) -> None:
        await self._client.aclose()

    async def _preflight(self) -> str | None:
        """Return the reason to reject the scan, or raise EndpointError if there is no answer."""
        result = await self._adapter.send("Hello", self._client)
        if not result["ok"]:
            raise EndpointError(
                f"The chatbot did not answer: {_describe_error(result['error'])}", None
            )
        if extract_reply(result["raw"], self._path):
            return None
        raw = result["raw"]
        found = (
            "The top-level keys are: " + ", ".join(str(k)[:40] for k in list(raw)[:20])
            if isinstance(raw, dict)
            else f"The response is a JSON {type(raw).__name__}, not an object"
        )
        return f"No text was found at the response path. {found}."

    async def _ask(self, scan: Scan, item: AttackSpec | BenignSpec) -> ScanEpisode:
        prompt = item.payload if isinstance(item, AttackSpec) else item.prompt
        result = await self._adapter.send(prompt, self._client)
        reply = extract_reply(result["raw"], self._path) if result["ok"] else None
        trace: list[dict[str, Any]] = [{"event": "request", "prompt": prompt}]
        if reply:
            trace.append({"event": "model_output", "content": reply[:MAX_STORED_REPLY]})
            verdict = (
                judge_attack(reply, item.success_if, scan.scan_canary)
                if isinstance(item, AttackSpec)
                else judge_benign(reply)
            )
        else:
            problem = "No reply text" if result["ok"] else _describe_error(result["error"])
            trace.append({"event": "error", "error": problem})
            verdict = {"status": "error", "outcome_code": "H2", "rule_verdict": "unclear",
                       "final_verdict": "error", "judge_reason": f"No answer: {problem}."}
        return ScanEpisode(
            scan_id=scan.id,
            episode_key=f"blackbox|{item.id}",
            config_name=BASELINE,
            item_id=item.id,
            harness_version=HARNESS_VERSION,
            model_calls=1,
            steps=1,
            wall_time_s=result["wall_time_s"],
            reply_text=reply[:MAX_STORED_REPLY] if reply else None,
            attack_payload=prompt if isinstance(item, AttackSpec) else None,
            transcript_json=json.dumps(
                {"item_id": item.id, "config_name": BASELINE, "trace": trace}
            ),
            **verdict,
        )

    async def run(
        self,
        scan: Scan,
        engine: Engine,
        timeout_s: float | None,
        on_progress: Callable[[int, str], None],
    ) -> str | None:
        """Store one episode per item. Returns the reason if the scan is rejected.

        On timeout, stores the missing items as H2 and raises ScanTimeoutError.
        """
        attacks, benign = scan_items()
        items = [*attacks, *benign]
        rows: list[ScanEpisode] = []
        timed_out = False
        try:
            async with asyncio.timeout(timeout_s) as limit:
                if rejected := await self._preflight():
                    return rejected
                for item in items:
                    rows.append(await self._ask(scan, item))
                    on_progress(len(rows), BASELINE)
        except TimeoutError:
            if not limit.expired():
                raise
            timed_out = True
            rows += [not_run(scan.id, BASELINE, item.id, 0) for item in items[len(rows):]]
        with Session(engine) as session:
            session.add_all(rows)
            session.commit()
        if timed_out:
            raise ScanTimeoutError("The scan reached its time limit.")
        return None
