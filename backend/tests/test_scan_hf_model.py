"""Step S6.1: link parsing and every rejection, with a mocked Hub."""

from __future__ import annotations

import json
from types import SimpleNamespace

import httpx2
import pytest
from huggingface_hub.errors import (
    GatedRepoError,
    HfHubHTTPError,
    RepositoryNotFoundError,
    RevisionNotFoundError,
)

import app.scan.hf_model as hf
from app.scan.hf_model import HfModelError, HubUnavailableError, check_repo, parse_link

SHA = "a" * 40


@pytest.mark.parametrize(
    ("link", "expected"),
    [
        ("org/model", ("org/model", None)),
        (" https://huggingface.co/org/model ", ("org/model", None)),
        ("https://huggingface.co/org/model/", ("org/model", None)),
        ("https://huggingface.co/org/model/tree/dev", ("org/model", "dev")),
        ("org/model@v1.0", ("org/model", "v1.0")),
    ],
)
def test_links_that_are_accepted(link, expected) -> None:
    assert parse_link(link) == expected


@pytest.mark.parametrize(
    "link",
    ["", "model", "a/b/c", "../etc", "org/..", "https://evil.com/org/model",
     "https://huggingface.co.evil.com/org/model", "https://huggingface.co/datasets/org/data",
     "https://huggingface.co/org/model?x=1", "org/mo del", "org/model@", "org/model@a b",
     "https://user:pw@huggingface.co/org/model"],
)
def test_links_that_are_refused(link) -> None:
    with pytest.raises(HfModelError):
        parse_link(link)


class FakeHub:
    """model_info and hf_hub_download for one good repository, changed per test."""

    def __init__(self) -> None:
        self.files = {"config.json": {"architectures": ["Qwen2ForCausalLM"]},
                      "tokenizer_config.json": {"chat_template": "{{ messages }}"}}
        self.names = ["model.safetensors", "config.json", "tokenizer_config.json"]
        self.sizes: dict[str, int] = {}
        self.fields = dict(sha=SHA, gated=False, pipeline_tag="text-generation",
                           safetensors=SimpleNamespace(total=3_000_000_000))
        self.error: Exception | None = None
        self.download_error: Exception | None = None
        self.tokens: list = []

    def model_info(self, repo_id, *, revision, timeout, files_metadata, token):
        self.tokens.append(token)
        if self.error:
            raise self.error
        siblings = [SimpleNamespace(rfilename=n, size=self.sizes.get(n, 100)) for n in self.names]
        return SimpleNamespace(siblings=siblings, **self.fields)

    def hf_hub_download(self, repo_id, filename, *, revision, local_dir, token):
        self.tokens.append(token)
        assert revision == SHA  # the resolved commit, not a moving branch
        if self.download_error:
            raise self.download_error
        path = f"{local_dir}/{filename}"
        with open(path, "w", encoding="utf-8") as f:
            json.dump(self.files[filename], f)
        return path


@pytest.fixture
def hub(monkeypatch) -> FakeHub:
    fake = FakeHub()
    monkeypatch.setattr(hf, "model_info", fake.model_info)
    monkeypatch.setattr(hf, "hf_hub_download", fake.hf_hub_download)
    return fake


def _http(cls, status: int):
    request = httpx2.Request("GET", "https://huggingface.co/api/models/org/model")
    return cls("server text", response=httpx2.Response(status, request=request))


def test_a_good_repository(hub) -> None:
    info = check_repo("org/model", None, None)
    assert (info.repo, info.sha) == ("org/model", SHA)
    assert (info.param_count, info.architecture) == (3_000_000_000, "Qwen2ForCausalLM")
    assert set(hub.tokens) == {False}  # never a token saved on this machine


def test_the_token_is_only_passed_on(hub) -> None:
    hub.fields["gated"] = "manual"
    check_repo("org/model", "main", "hf-secret")
    assert set(hub.tokens) == {"hf-secret"}


def test_a_separate_chat_template_file_counts(hub) -> None:
    hub.files["tokenizer_config.json"] = {}
    hub.names.append("chat_template.jinja")
    assert check_repo("org/model", None, None).sha == SHA


def _set(hub: FakeHub, **fields) -> None:
    hub.fields.update(fields)


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda h: setattr(h, "error", _http(RepositoryNotFoundError, 404)), "not found"),
        (lambda h: setattr(h, "error", _http(RevisionNotFoundError, 404)), "revision"),
        (lambda h: _set(h, gated="auto"), "accept the licence on Hugging Face"),
        (lambda h: setattr(h, "download_error", _http(GatedRepoError, 403)),
         "accept the licence on Hugging Face"),
        (lambda h: setattr(h, "names", ["config.json"]), "no safetensors"),
        (lambda h: setattr(h, "names", ["pytorch_model.bin", "config.json"]),
         "loads safetensors only, for safety"),
        (lambda h: _set(h, safetensors=None), "number of parameters"),
        (lambda h: _set(h, safetensors=SimpleNamespace(total=4_500_000_001)), "4.5 billion"),
        (lambda h: h.files.update({"config.json": {"architectures": ["GPT2LMHeadModel"]}}),
         "GPT2LMHeadModel"),
        (lambda h: h.files.update({"config.json": {}}), "architecture"),
        (lambda h: h.files["config.json"].update(auto_map={"x": "y"}), "own code"),
        (lambda h: h.files["config.json"].update(quantization_config={"bits": 4}), "quantised"),
        (lambda h: h.files.update({"tokenizer_config.json": {}}), "chat template"),
        (lambda h: h.names.remove("tokenizer_config.json"), "tokenizer_config.json"),
        (lambda h: h.sizes.update({"config.json": 50_000_000}), "too large"),
        (lambda h: h.files.update({"config.json": ["not", "an", "object"]}), "config.json"),
        (lambda h: _set(h, pipeline_tag="image-classification"), "chat model"),
    ],
)
def test_every_rejection(hub, change, message) -> None:
    change(hub)
    with pytest.raises(HfModelError, match=message) as caught:
        check_repo("org/model", None, None)
    assert "server text" not in str(caught.value)


def test_exactly_at_the_parameter_limit_is_allowed(hub) -> None:
    _set(hub, safetensors=SimpleNamespace(total=4_500_000_000))
    assert check_repo("org/model", None, None).param_count == 4_500_000_000


@pytest.mark.parametrize("error", [_http(HfHubHTTPError, 500), TimeoutError("slow")])
def test_an_unreachable_hub_is_not_a_rejection(hub, error) -> None:
    hub.error = error
    with pytest.raises(HubUnavailableError):
        check_repo("org/model", None, None)


def test_a_wrong_token_is_named(hub) -> None:
    hub.error = _http(HfHubHTTPError, 401)
    with pytest.raises(HfModelError, match="token"):
        check_repo("org/model", None, "hf-bad-token")
