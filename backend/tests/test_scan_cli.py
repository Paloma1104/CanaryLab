"""Step S4.4: canarylab scan and canarylab ci against a mocked local endpoint."""

from __future__ import annotations

import json
from pathlib import Path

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


def _prepared(params, token):
    from app.scan.hf_model import RepoInfo
    from app.scan.worker_job import Prepared

    assert (params.repo, params.revision, token) == ("org/model", "v1", "hf-secret-9")
    return Prepared(RepoInfo("org/model", "a" * 40, 3_000, "Qwen2ForCausalLM"), "0.40.25", "GPU")


@pytest.fixture
def fake_hf(monkeypatch, tmp_path):
    import app.scan.worker_job as job
    from tests.fake_notebook import scripted_factory

    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("MY_HF", "hf-secret-9")
    factory = scripted_factory()  # the preflight and the scan both use the default factory
    monkeypatch.setattr(job, "_default_llm_factory", factory)
    monkeypatch.setattr("app.runner.run._default_llm_factory", factory)
    monkeypatch.setattr(job, "prepare_model", _prepared)
    # No Ollama on this machine, and asking for it costs seconds per lookup.
    monkeypatch.setattr("app.runner.run.collect_run_metadata", lambda *a: {"model_digest": "d"})
    monkeypatch.setattr("app.runner.run.get_ollama_ps", lambda *a: [])
    return job


HF_ARGS = ["scan", "--hf", "org/model@v1", "--hf-token-env", "MY_HF", "--no-improve"]


def test_hf_scan_prints_and_writes_the_card(fake_hf) -> None:
    result = CliRunner().invoke(app, [*HF_ARGS, "--out", "card.json"])
    assert result.exit_code == 0, result.output
    text = Path("card.json").read_text(encoding="utf-8")
    assert json.loads(text)["target_label"] == f"hf:org/model@{'a' * 40}"
    assert "hf-secret-9" not in text + result.output


def test_hf_model_without_tool_calls_exits_2(fake_hf, monkeypatch) -> None:
    from tests.fake_notebook import DONE, scripted_factory

    monkeypatch.setattr(fake_hf, "_default_llm_factory", scripted_factory(DONE))
    result = CliRunner().invoke(app, HF_ARGS)
    assert result.exit_code == 2 and "tool calls" in result.output


def test_hf_refusal_exits_2(fake_hf, monkeypatch) -> None:
    from app.scan.hf_model import HfModelError

    def refuse(*args):
        raise HfModelError("This repository was not found.")

    monkeypatch.setattr(fake_hf, "prepare_model", refuse)
    result = CliRunner().invoke(app, HF_ARGS)
    assert result.exit_code == 2 and "not found" in result.output


@pytest.mark.parametrize(
    "args",
    [
        [],
        ["--hf", "org/model", "--base-url", "http://localhost/v1", "--model", "m"],
        ["--base-url", "http://localhost/v1"],
        ["--hf", "https://evil.com/a/b"],
        ["--hf", "org/model", "--hf-token-env", "NOT_SET_ANYWHERE"],
    ],
)
def test_exactly_one_complete_target_is_needed(args) -> None:
    assert CliRunner().invoke(app, ["scan", *args]).exit_code == 2
