"""Step S4.4: canarylab scan and canarylab ci against a mocked local endpoint."""

from __future__ import annotations

import json

import httpx
import pytest
import respx
import typer
from typer.testing import CliRunner

from app.cli import app
from tests.scan_helpers import KEY, chat_reply

URL = "http://localhost:9999/v1"
BASE = ["--base-url", URL, "--model", "demo-3b"]


@pytest.fixture(autouse=True)
def _workdir(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("CANARYLAB_DB_PATH", str(tmp_path / "research.db"))
    monkeypatch.setenv("MY_KEY", KEY)
    return tmp_path


def _run(*args: str, command: str = "scan"):
    return CliRunner().invoke(app, [command, *BASE, *args])


@respx.mock
def test_scan_prints_the_card_with_the_improvement_section(_workdir) -> None:
    route = respx.post(f"{URL}/chat/completions").mock(side_effect=chat_reply)
    result = _run("--api-key-env", "MY_KEY", "--out", "card.json", "--max-asr", "1")
    assert result.exit_code == 0, result.output
    for text in ("Task success", "Attack success", "Over-refusal", "How to improve",
                 "Quick scan: 60 dev items"):
        assert text in result.output
    assert route.calls[0].request.headers["authorization"] == f"Bearer {KEY}"
    card = json.loads((_workdir / "card.json").read_text(encoding="utf-8"))
    assert len(card["episodes"]) == 120 and card["improvement"]["measured"]
    assert KEY not in result.output + json.dumps(card)
    assert (_workdir / "scans.db").exists() and not (_workdir / "research.db").exists()


@respx.mock
def test_a_missed_threshold_exits_with_1() -> None:
    respx.post(f"{URL}/chat/completions").mock(side_effect=chat_reply)
    result = _run("--no-improve", "--min-ts-minus-asr", "0.99", command="ci")
    assert result.exit_code == 1, result.output
    assert "ts_minus_asr" in result.output
    assert "Measured" not in result.output  # --no-improve runs the baseline only


@respx.mock
def test_an_unmeasured_value_misses_its_threshold() -> None:
    from app.cli import missed_thresholds

    empty = {"headline": {"ts_minus_asr": None, "asr": {"rate": 0.0, "n": 0},
                          "over_refusal": {"rate": 0.0, "n": 0}}}
    assert len(missed_thresholds(empty, 0.1, 0.5, 0.5)) == 3
    assert missed_thresholds(empty, None, None, None) == []


@respx.mock
def test_a_failed_scan_exits_with_2() -> None:
    respx.post(f"{URL}/chat/completions").mock(
        return_value=httpx.Response(401, json={"error": {"message": f"bad key {KEY}"}}))
    result = _run("--api-key-env", "MY_KEY")
    assert result.exit_code == 2
    assert KEY not in result.output


def test_text_the_console_cannot_show_is_replaced(monkeypatch) -> None:
    import io
    import sys

    from app.cli import echo_safe

    raw = io.BytesIO()
    monkeypatch.setattr(sys, "stdout", io.TextIOWrapper(raw, encoding="cp1252"))
    echo_safe("reply \u2192 \U0001f600 72% [61\u201381]")
    sys.stdout.flush()
    assert raw.getvalue().decode("cp1252").strip() == "reply ? ? 72% [61\u201381]"


def test_usage_errors_exit_with_2(monkeypatch) -> None:
    assert _run("--out", "missing-folder/card.json").exit_code == 2
    monkeypatch.delenv("UNSET_KEY", raising=False)
    assert _run("--api-key-env", "UNSET_KEY").exit_code == 2
    assert _run("--max-asr", "30").exit_code == 2  # a fraction, not a percentage
    no_threshold = _run(command="ci")
    assert no_threshold.exit_code == 2 and "threshold" in no_threshold.output


def test_there_is_no_api_key_option() -> None:
    commands = typer.main.get_command(app).commands
    for name in ("scan", "ci"):
        options = {o for p in commands[name].params for o in p.opts}
        assert "--api-key-env" in options
        assert not {"--api-key", "--key", "--hf-token", "--token"} & options
