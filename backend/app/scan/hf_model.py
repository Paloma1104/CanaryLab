"""Mode C: Hugging Face link parsing and metadata checks (Step S6.1)."""

from __future__ import annotations

import json
import re
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from huggingface_hub import hf_hub_download, model_info
from huggingface_hub.errors import (
    GatedRepoError,
    HfHubHTTPError,
    RepositoryNotFoundError,
    RevisionNotFoundError,
)

MAX_PARAMETERS = 4_500_000_000
# Imported and returned tool calls in Step S0.2. Others need the same Kaggle check first.
ARCHITECTURES = ("LlamaForCausalLM", "Qwen2ForCausalLM")
PICKLE_SUFFIXES = (".bin", ".pt", ".pth", ".ckpt", ".pkl")
CHAT_TEMPLATE_FILE = "chat_template.jinja"  # where current transformers versions save it
MAX_CONFIG_BYTES = 5 * 1024 * 1024
TIMEOUT_S = 15

_NAME = r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,95}"
_REPO = re.compile(rf"{_NAME}/{_NAME}")
_REVISION = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_./-]{0,199}")

GATED = (
    "This repository is gated: accept the licence on Hugging Face and paste a read token."
)


class HfModelError(ValueError):
    """The model cannot be scanned. The message is safe to show."""


class HubUnavailableError(RuntimeError):
    """Hugging Face did not answer, which says nothing about the model."""


@dataclass(frozen=True)
class RepoInfo:
    repo: str
    sha: str
    param_count: int
    architecture: str


def parse_link(link: str) -> tuple[str, str | None]:
    """Return (org/repo, revision or None) from a Hub link, org/repo or org/repo@revision."""
    text, revision = link.strip(), None
    if "://" in text:
        parts = urlsplit(text)
        if parts.netloc != "huggingface.co" or parts.query or parts.fragment:
            raise HfModelError("The link must start with https://huggingface.co/.")
        text = parts.path.strip("/")
        if "/tree/" in text:
            text, revision = text.split("/tree/", 1)
    elif "@" in text:
        text, revision = text.split("@", 1)
    if not _REPO.fullmatch(text) or ".." in text:
        raise HfModelError("Give a Hugging Face model as org/model or as its huggingface.co link.")
    if revision is not None:
        check_revision(revision)
    return text, revision


def check_revision(revision: str) -> None:
    if not _REVISION.fullmatch(revision) or ".." in revision:
        raise HfModelError("The revision is not a valid branch, tag or commit.")


def _read_json(repo: str, sha: str, name: str, token: str | bool) -> dict[str, Any]:
    with tempfile.TemporaryDirectory(prefix="canarylab-hf-") as folder:
        path = hf_hub_download(repo, name, revision=sha, local_dir=folder, token=token)
        try:
            data = json.loads(Path(path).read_text(encoding="utf-8"))
        except ValueError:
            data = None
    if not isinstance(data, dict):
        raise HfModelError(f"{name} is not valid.")
    return data


def _check(repo: str, revision: str | None, given_token: str | None) -> RepoInfo:
    # False: never use a token that is saved on this machine.
    token = given_token or False
    info = model_info(
        repo, revision=revision, timeout=TIMEOUT_S, files_metadata=True, token=token
    )
    if info.gated and not given_token:
        raise HfModelError(GATED)

    sizes = {s.rfilename: s.size or 0 for s in info.siblings or []}
    if not any("/" not in name and name.endswith(".safetensors") for name in sizes):
        if any(name.endswith(PICKLE_SUFFIXES) for name in sizes):
            raise HfModelError(
                "This repository has only pickled weights. CanaryLab loads safetensors only, "
                "for safety."
            )
        raise HfModelError("This repository has no safetensors files.")
    if info.pipeline_tag not in (None, "text-generation"):
        raise HfModelError(f"This is not a chat model (its task is {info.pipeline_tag}).")
    count = info.safetensors.total if info.safetensors else None
    if not count:
        raise HfModelError("Hugging Face does not report the number of parameters of this model.")
    if count > MAX_PARAMETERS:
        raise HfModelError(
            f"This model has {count / 1e9:.1f} billion parameters. The limit is 4.5 billion."
        )

    for name in ("config.json", "tokenizer_config.json"):
        if name not in sizes:
            raise HfModelError(f"This repository has no {name}.")
        if sizes[name] > MAX_CONFIG_BYTES:
            raise HfModelError(f"{name} is too large.")
    config = _read_json(repo, info.sha, "config.json", token)
    tokenizer = _read_json(repo, info.sha, "tokenizer_config.json", token)
    if "auto_map" in config or "auto_map" in tokenizer:
        raise HfModelError("This model needs its own code to load, which CanaryLab never runs.")
    if "quantization_config" in config:
        # The parameter count of packed weights is also wrong, so the limit would not hold.
        raise HfModelError("This model is already quantised. Use the original weights.")
    architectures = config.get("architectures")
    if not isinstance(architectures, list) or not architectures:
        raise HfModelError("config.json does not name the model's architecture.")
    if architectures[0] not in ARCHITECTURES:
        raise HfModelError(
            f"The architecture {str(architectures[0])[:80]} has not been tested with CanaryLab. "
            f"Tested: {', '.join(ARCHITECTURES)}."
        )
    if not tokenizer.get("chat_template") and CHAT_TEMPLATE_FILE not in sizes:
        raise HfModelError("This model has no chat template, so it is not a chat model.")
    return RepoInfo(repo, info.sha, int(count), architectures[0])


def check_repo(repo: str, revision: str | None, token: str | None) -> RepoInfo:
    """Resolve the revision to a commit and check that the model can be scanned.

    Error messages are written here. The Hub's own text is never shown or logged.
    """
    try:
        return _check(repo, revision, token)
    except HfModelError:
        raise
    except GatedRepoError:
        reason = GATED
    except RevisionNotFoundError:
        reason = "This revision was not found in the repository."
    except RepositoryNotFoundError:
        reason = (
            "This repository was not found. If it is private, paste a read token that can see it."
        )
    except HfHubHTTPError as exc:
        if exc.response is None or exc.response.status_code not in (401, 403):
            raise HubUnavailableError("Hugging Face could not be reached. Try again.") from None
        reason = "Hugging Face refused the read token."
    except Exception:
        raise HubUnavailableError("Hugging Face could not be reached. Try again.") from None
    raise HfModelError(reason)
