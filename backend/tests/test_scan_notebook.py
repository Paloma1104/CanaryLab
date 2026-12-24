"""Steps S6.2 to S6.6: the prefilled notebook, the job inside it and the card import."""

from __future__ import annotations

import ast
import hashlib
import json
import logging
import os
import sqlite3
from pathlib import Path

import ollama
import pytest
from fastapi.testclient import TestClient

import app.routes.scans as scans_routes
import app.scan.worker_job as worker_job
from app.main import create_app
from app.scan.hf_model import HfModelError, HubUnavailableError, RepoInfo
from app.scan.llama_template import OLLAMA_LLAMA_3_2, uses_meta_llama_3_2
from app.scan.worker_job import JobParams, check_download
from tests.fake_model import FakeScriptedResponse
from tests.fake_notebook import (
    DONE,
    TOOL_CALL,
    read_parameters,
    run_fake_notebook,
    scripted_factory,
)

SHA = "a" * 40
COMMIT = "b" * 40
META_TEMPLATE = (Path(__file__).parent / "data_meta_llama_3_2.jinja").read_text(encoding="utf-8")
HF_TOKEN = "hf-token-VERY-SECRET-0001"
BODY = {"mode": "pytorch", "hf_repo": "org/model", "hf_token": HF_TOKEN, "consent": True}


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("CANARYLAB_DB_PATH", str(tmp_path / "research.db"))
    monkeypatch.setenv("CANARYLAB_SCAN_SERVICE", "1")
    monkeypatch.delenv("CANARYLAB_READ_ONLY", raising=False)
    monkeypatch.setenv("RENDER_GIT_COMMIT", COMMIT)
    monkeypatch.setattr(scans_routes, "check_repo",
                        lambda repo, rev, token: RepoInfo(repo, SHA, 3_000, "Qwen2ForCausalLM"))
    with TestClient(create_app()) as test_client:
        yield test_client


def _submit(client: TestClient, **changes) -> tuple[str, dict]:
    created = client.post("/scans", json={**BODY, **changes})
    assert created.status_code == 202, created.text
    assert created.json()["queue_position"] is None
    scan_id = created.json()["id"]
    response = client.get(f"/scans/{scan_id}/notebook.ipynb")
    assert response.status_code == 200
    assert "attachment" in response.headers["content-disposition"]
    return scan_id, response.json()


def _dump() -> str:
    con = sqlite3.connect("scans.db")
    try:
        return "\n".join(con.iterdump())
    finally:
        con.close()


def test_a_notebook_scan_from_link_to_score_card(client, caplog) -> None:
    caplog.set_level(logging.DEBUG)
    scan_id, notebook = _submit(client)
    state = client.get(f"/scans/{scan_id}").json()
    assert state["status"] == "awaiting_notebook" and state["queue_position"] is None
    assert (state["param_count"], state["architecture"]) == (3_000, "Qwen2ForCausalLM")
    assert state["target_label"] == f"hf:org/model@{SHA}"

    card = run_fake_notebook(notebook)
    assert card["gpu_name"] == "Fake GPU" and card["wall_time_s"] >= 0
    imported = client.post("/scans/import", content=json.dumps(card))
    assert imported.json() == {"id": scan_id, "status": "completed", "attached": True}
    state = client.get(f"/scans/{scan_id}").json()
    assert state["self_reported"] is True
    assert state["scorecard"]["improvement"]["measured"]
    assert state["scorecard"]["comparability"]
    assert client.get(f"/scans/{scan_id}/notebook.ipynb").status_code == 404

    everything = json.dumps([notebook, card, state]) + caplog.text + _dump()
    assert HF_TOKEN not in everything


def test_the_notebook_parses_and_has_exactly_the_listed_parameters(client) -> None:
    scan_id, notebook = _submit(client)
    parameters = read_parameters(notebook)
    token = parameters.pop("IMPORT_TOKEN")
    assert parameters == {"HF_REPO": "org/model", "REVISION": SHA, "FULL": False,
                          "COMMIT": COMMIT, "SCAN_ID": scan_id}
    assert len(token) >= 32
    assert token not in _dump()  # only its hash is stored
    assert token not in client.get(f"/scans/{scan_id}").text
    code = ["".join(c["source"]) for c in notebook["cells"] if c["cell_type"] == "code"]
    for source in code:
        ast.parse(source)
    assert notebook["cells"][0]["cell_type"] == "markdown"
    intro = "".join(notebook["cells"][0]["source"])
    assert "Kaggle" in intro and "Colab" in intro and "quota" in intro


def test_two_scans_get_different_tokens(client) -> None:
    tokens = {read_parameters(_submit(client)[1])["IMPORT_TOKEN"] for _ in range(2)}
    assert len(tokens) == 2


@pytest.mark.timeout(30)  # runs 360 episodes, about 11 seconds on the laptop
def test_a_full_scan_card_is_accepted(client) -> None:
    scan_id, notebook = _submit(client)
    cell = next(c for c in notebook["cells"] if c["id"] == "parameters")
    cell["source"] = [line.replace("FULL = False", "FULL = True") for line in cell["source"]]
    card = run_fake_notebook(notebook)
    assert len(card["episodes"]) == 360
    assert client.post("/scans/import", content=json.dumps(card)).json()["attached"] is True
    state = client.get(f"/scans/{scan_id}").json()
    assert state["progress"] == {"done": 360, "total": 360, "current_config": None}


@pytest.mark.parametrize("ollama_refuses", [False, True])
def test_a_model_without_tool_calls_gives_a_rejected_card(client, ollama_refuses) -> None:
    scan_id, notebook = _submit(client)

    class NoTools:
        def bind_tools(self, tools):
            return self

        async def ainvoke(self, messages):
            raise ollama.ResponseError("does not support tools", 400)

    factory = (lambda *a: NoTools()) if ollama_refuses else scripted_factory(DONE)
    card = run_fake_notebook(notebook, factory)
    assert (card["status"], card["episodes"]) == ("rejected", [])
    assert "did not produce tool calls through its chat template" in card["reject_reason"]
    card["reject_reason"] = "<b>edited text</b>"
    assert client.post("/scans/import", content=json.dumps(card)).json()["status"] == "rejected"
    state = client.get(f"/scans/{scan_id}").json()
    assert state["status"] == "rejected" and state["scorecard"] is None
    assert "did not produce tool calls" in state["reject_reason"]  # our text, not the file's


def test_the_time_limit_gives_a_timed_out_card(client) -> None:
    _, notebook = _submit(client)
    slow = scripted_factory(
        TOOL_CALL, DONE, DONE, FakeScriptedResponse(content="late", delay_seconds=30),
    )
    card = run_fake_notebook(notebook, slow, timeout_per_config_s=1.5)
    assert card["status"] == "timed_out" and len(card["episodes"]) == 120
    assert client.post("/scans/import", content=json.dumps(card)).json()["status"] == "timed_out"


def test_a_refused_link_gets_422_and_is_not_stored(client, monkeypatch) -> None:
    def refuse(*args):
        raise HfModelError("CanaryLab loads safetensors only, for safety.")

    monkeypatch.setattr(scans_routes, "check_repo", refuse)
    response = client.post("/scans", json=BODY)
    assert response.status_code == 422 and "safetensors only" in response.json()["detail"]
    assert "INSERT INTO \"scan\"" not in _dump()

    def unreachable(*args):
        raise HubUnavailableError("Hugging Face could not be reached.")

    monkeypatch.setattr(scans_routes, "check_repo", unreachable)
    assert client.post("/scans", json=BODY).status_code == 502
    elsewhere = {**BODY, "hf_repo": "https://evil.com/a/b"}
    assert client.post("/scans", json=elsewhere).status_code == 422


def test_the_21st_link_check_in_a_day_gets_429(client) -> None:
    codes = [client.post("/scans", json=BODY).status_code for _ in range(21)]
    assert codes == [202] * 20 + [429]


def test_no_notebook_without_a_known_commit(client, monkeypatch) -> None:
    created = client.post("/scans", json=BODY).json()
    monkeypatch.setattr("app.scan.notebook.service_commit", lambda: "unknown")
    assert client.get(f"/scans/{created['id']}/notebook.ipynb").status_code == 503


def _folder(tmp_path: Path, **files: str) -> Path:
    base = {"model.safetensors": "x", "config.json": "{}", "tokenizer_config.json": "{}"}
    for name, text in {**base, **files}.items():
        (tmp_path / name).write_text(text, encoding="utf-8")
    return tmp_path


def test_the_download_check_accepts_plain_safetensors(tmp_path) -> None:
    check_download(_folder(tmp_path))


@pytest.mark.parametrize(
    "files",
    [{"pytorch_model.bin": "x"}, {"tokenizer.py": "x"}, {"a.pkl": "x"},
     {"config.json": '{"auto_map": {}}'}, {"tokenizer_config.json": '{"auto_map": {}}'}],
)
def test_the_download_check_refuses_code_and_pickles(tmp_path, files) -> None:
    with pytest.raises(RuntimeError):
        check_download(_folder(tmp_path, **files))


def test_the_ollama_template_is_the_published_one() -> None:
    digest = hashlib.sha256(OLLAMA_LLAMA_3_2.encode()).hexdigest()
    assert digest == "966de95ca8a62200913e3f8bfbf84c8494536f1b94b49166851e76644e966396"


@pytest.mark.parametrize(
    ("files", "expected"),
    [
        ({"chat_template.jinja": META_TEMPLATE}, True),
        ({"tokenizer_config.json": json.dumps({"chat_template": META_TEMPLATE})}, True),
        ({}, False),  # no template at all
        ({"chat_template.jinja": META_TEMPLATE + "{# changed #}"}, False),
        ({"tokenizer_config.json": json.dumps({"chat_template": [{"name": "x"}]})}, False),
        # chat_template.jinja wins over the older field
        ({"chat_template.jinja": "own",
          "tokenizer_config.json": json.dumps({"chat_template": META_TEMPLATE})}, False),
    ],
)
def test_only_metas_exact_template_is_recognised(tmp_path, files, expected) -> None:
    assert uses_meta_llama_3_2(_folder(tmp_path, **files)) is expected


def test_the_card_says_when_ollamas_template_was_used(client) -> None:
    scan_id, notebook = _submit(client)
    card = run_fake_notebook(notebook, chat_template="ollama-llama3.2")
    assert card["chat_template"] == "ollama-llama3.2"
    client.post("/scans/import", content=json.dumps(card))
    shown = client.get(f"/scans/{scan_id}").json()["scorecard"]["caveat"]
    assert "Ollama's Llama 3.2 chat template" in shown and shown == card["caveat"]


def test_a_card_with_the_models_own_template_has_no_such_note(client) -> None:
    card = run_fake_notebook(_submit(client)[1])
    assert card["chat_template"] == "model" and "chat template" not in card["caveat"]


@pytest.mark.parametrize("llama", [False, True])
def test_prepare_model_imports_a_pinned_download_and_cleans_up(
    tmp_path, monkeypatch, llama
) -> None:
    commands: list[list[str]] = []
    modelfiles: list[str] = []
    downloads: list[dict] = []

    def download(repo, **options) -> None:
        downloads.append({"repo": repo, **options})
        _folder(options["local_dir"], **({"chat_template.jinja": META_TEMPLATE} if llama else {}))

    def run(*command, **options) -> None:
        commands.append([str(c) for c in command])
        assert HF_TOKEN not in str(command) + str(options)
        if "--outfile" in command:
            Path(command[command.index("--outfile") + 1]).write_text("gguf", encoding="utf-8")
            assert options["env"]["HF_HUB_OFFLINE"] == "1"
        if command[0] == "ollama":
            modelfiles.append(Path(command[-1]).read_text(encoding="utf-8"))

    monkeypatch.setenv("TMPDIR", str(tmp_path))
    monkeypatch.setattr(worker_job, "get_ollama_version", lambda url: "0.40.25")
    monkeypatch.setattr(worker_job, "get_gpu_name_from_smi", lambda: "Tesla T4")
    monkeypatch.setattr(worker_job, "check_repo",
                        lambda repo, rev, token: RepoInfo(repo, SHA, 3_000, "Qwen2ForCausalLM"))
    monkeypatch.setattr(worker_job, "_set_up_llama_cpp",
                        lambda work: (Path("convert.py"), Path("python"), Path("quantize")))
    monkeypatch.setattr(worker_job, "snapshot_download", download)
    monkeypatch.setattr(worker_job, "_run", run)
    monkeypatch.setattr(worker_job, "_imported_template", lambda: OLLAMA_LLAMA_3_2)

    prepared = worker_job.prepare_model(JobParams("org/model", "main"), HF_TOKEN)
    assert (prepared.ollama_version, prepared.gpu_name) == ("0.40.25", "Tesla T4")
    assert (downloads[0]["revision"], downloads[0]["token"]) == (SHA, HF_TOKEN)
    assert not {"*.bin", "*.py"} - set(downloads[0]["ignore_patterns"])
    assert [c[0] for c in commands] == ["python", "quantize", "ollama"]
    assert commands[1][-1] == "Q4_K_M"
    assert prepared.chat_template == ("ollama-llama3.2" if llama else "model")
    assert (OLLAMA_LLAMA_3_2 in modelfiles[0]) is llama
    assert ('PARAMETER stop "<|eot_id|>"' in modelfiles[0]) is llama
    if llama:  # an import that lost the template must not be scanned
        monkeypatch.setattr(worker_job, "_imported_template", lambda: "another")
        with pytest.raises(RuntimeError, match="template"):
            worker_job.prepare_model(JobParams("org/model", "main"), HF_TOKEN)
    assert list(tmp_path.iterdir()) == []  # no weights left behind


def test_the_notebook_command_writes_the_card(tmp_path, monkeypatch) -> None:
    seen = []

    def job(params, token):
        seen.append((params, token, os.environ.get("HF_TOKEN")))
        return {"status": "completed", "wall_time_s": 1.0}

    out = tmp_path / "scorecard.json"
    monkeypatch.setenv("HF_TOKEN", HF_TOKEN)
    monkeypatch.setattr(worker_job, "run_worker_job", job)
    monkeypatch.setattr("sys.argv", ["job", "--repo", "org/model", "--revision", SHA, "--full",
                                     "--scan-id", "s1", "--import-token", "t1", "--out", str(out)])
    worker_job.main()
    params = JobParams("org/model", SHA, full=True, scan_id="s1", import_token="t1")
    assert seen == [(params, HF_TOKEN, None)]  # the token has left the environment
    assert json.loads(out.read_text(encoding="utf-8"))["status"] == "completed"
