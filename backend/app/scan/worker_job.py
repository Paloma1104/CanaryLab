"""Mode C: the job that runs inside the visitor's notebook (Step S6.2).

It downloads and imports the model, runs the scan on the local Ollama and writes
scorecard.json. It sends nothing anywhere: the visitor carries the file back.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import shutil
import subprocess
import tarfile
import time
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from uuid import uuid4

import ollama
from huggingface_hub import snapshot_download
from sqlalchemy.engine import Engine
from sqlmodel import Session, create_engine, select
from sqlmodel.pool import StaticPool

from app.config import get_settings
from app.models import utc_now_iso
from app.runner.ollama_meta import get_gpu_name_from_smi, get_ollama_version
from app.runner.run import _default_llm_factory
from app.scan.db import init_scan_db
from app.scan.hf_model import PICKLE_SUFFIXES, RepoInfo, check_repo, parse_link
from app.scan.llama_template import (
    OLLAMA_LLAMA_3_2,
    modelfile_lines,
    uses_meta_llama_3_2,
)
from app.scan.models import Scan, ScanEpisode
from app.scan.openai_compat import preflight
from app.scan.queue import (
    ITEMS_PER_CONFIG,
    SCAN_CONFIGS,
    ScanTimeoutError,
    run_scan_configs,
    version_fields,
)
from app.scan.scorecard import NO_NOTEBOOK_TOOL_CALL, build_summary, export_card

MODEL_NAME = "scan-model"
NUM_CTX = 8192
TIMEOUT_PER_CONFIG_S = 30 * 60

# The converter and quantiser of the Step S0.2 check, at the same pinned build.
LLAMA_CPP_URL = "https://github.com/ggml-org/llama.cpp"
LLAMA_CPP_TAG = "b13665"
LLAMA_CPP_COMMIT = "868803eb50d0c014f8c68a6ab94a877e90920416"
LLAMA_CPP_TGZ = f"llama-{LLAMA_CPP_TAG}-bin-ubuntu-x64.tar.gz"
LLAMA_CPP_SHA256 = "d1e44bf679332f12a788d4bd10206e906450feccfdfdfe1c046895f321b47b40"

ALLOW_PATTERNS = ["*.safetensors", "*.json", "tokenizer*", "*.model", "*.jinja"]
IGNORE_PATTERNS = ["*.py", *(f"*{s}" for s in PICKLE_SUFFIXES), "original/*"]


@dataclass(frozen=True)
class JobParams:
    repo: str
    revision: str | None
    full: bool = False
    improve: bool = True
    scan_id: str | None = None
    import_token: str | None = None


@dataclass(frozen=True)
class Prepared:
    """An imported model and the machine it runs on."""

    info: RepoInfo
    ollama_version: str
    gpu_name: str | None
    chat_template: str = "model"  # or "ollama-llama3.2"


def _run(*command: str | Path, **options: Any) -> None:
    print(f"--- {Path(str(command[0])).name} {command[1] if len(command) > 1 else ''}", flush=True)
    subprocess.run([str(c) for c in command], check=True, **options)


def check_download(folder: Path) -> None:
    """Refuse anything but safetensors and config files, before the converter opens it."""
    unsafe = (".py", *PICKLE_SUFFIXES)
    if bad := [p.name for p in folder.rglob("*") if p.suffix in unsafe]:
        raise RuntimeError(f"Refused files in the download: {bad}")
    if not list(folder.glob("*.safetensors")):
        raise RuntimeError("The download has no safetensors files.")
    for name in ("config.json", "tokenizer_config.json"):
        if "auto_map" in json.loads((folder / name).read_text(encoding="utf-8")):
            raise RuntimeError(f"{name} asks for the model's own code.")


def _set_up_llama_cpp(work: Path) -> tuple[Path, Path, Path]:
    """Return the converter script, its Python and llama-quantize, from one pinned build."""
    repo, venv = work / "llama.cpp", work / "convert-venv"
    _run("git", "clone", "--depth", "1", "--branch", LLAMA_CPP_TAG, LLAMA_CPP_URL, repo)
    head = subprocess.check_output(["git", "-C", str(repo), "rev-parse", "HEAD"], text=True)
    if head.strip() != LLAMA_CPP_COMMIT:
        raise RuntimeError(f"llama.cpp {LLAMA_CPP_TAG} is not at the expected commit.")
    python = venv / "bin" / "python"
    _run("uv", "venv", "--python", "3.12", venv)
    requirements = repo / "requirements" / "requirements-convert_hf_to_gguf.txt"
    _run("uv", "pip", "install", "--python", python,
         "--index-strategy", "unsafe-best-match", "-r", requirements)

    archive = work / LLAMA_CPP_TGZ
    urllib.request.urlretrieve(
        f"{LLAMA_CPP_URL}/releases/download/{LLAMA_CPP_TAG}/{LLAMA_CPP_TGZ}", archive
    )
    if hashlib.sha256(archive.read_bytes()).hexdigest() != LLAMA_CPP_SHA256:
        raise RuntimeError("The llama.cpp download does not match its checksum.")
    with tarfile.open(archive) as tar:
        tar.extractall(work / "bin", filter="data")
    quantize = next((work / "bin").rglob("llama-quantize"))
    probe = subprocess.run([str(quantize), "--help"], capture_output=True, text=True)
    if "Q4_K_M" not in probe.stdout + probe.stderr:
        print("The release build does not run here, so llama-quantize is built from source.")
        build = repo / "build"
        _run("cmake", "-S", repo, "-B", build, "-DCMAKE_BUILD_TYPE=Release", "-DGGML_NATIVE=OFF")
        _run("cmake", "--build", build, "--target", "llama-quantize", "-j", "4")
        quantize = build / "bin" / "llama-quantize"
    return repo / "convert_hf_to_gguf.py", python, quantize


def _imported_template() -> str:
    client = ollama.Client(host=get_settings().ollama_host)
    return client.show(MODEL_NAME).template or ""


def prepare_model(params: JobParams, token: str | None) -> Prepared:
    """Check, download and convert the model, then import it into the running Ollama."""
    ollama_version = get_ollama_version(get_settings().ollama_host)
    if ollama_version == "unknown":
        raise RuntimeError("Ollama is not running.")
    info = check_repo(params.repo, params.revision, token)
    work = Path(os.environ.get("TMPDIR", "/tmp")) / "canarylab-import"
    shutil.rmtree(work, ignore_errors=True)
    source, full, small = work / "source", work / "full.gguf", work / "q4_K_M.gguf"
    source.mkdir(parents=True)
    try:
        converter, python, quantize = _set_up_llama_cpp(work)
        snapshot_download(
            info.repo, revision=info.sha, local_dir=source, token=token or False,
            allow_patterns=ALLOW_PATTERNS, ignore_patterns=IGNORE_PATTERNS,
        )
        check_download(source)
        llama = uses_meta_llama_3_2(source)
        offline = {**os.environ, "HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1"}
        _run(python, converter, source, "--outfile", full, "--outtype", "auto", env=offline)
        shutil.rmtree(source)
        _run(quantize, full, small, "Q4_K_M")
        full.unlink()
        modelfile = work / "Modelfile"
        lines = f"FROM {small}\nPARAMETER num_ctx {NUM_CTX}\n"
        if llama:
            print("Using Ollama's Llama 3.2 chat template.", flush=True)
            lines += modelfile_lines()
        modelfile.write_text(lines, encoding="utf-8")
        _run("ollama", "create", MODEL_NAME, "-f", modelfile)
        if llama and _imported_template().strip() != OLLAMA_LLAMA_3_2:
            raise RuntimeError("Ollama did not keep the Llama 3.2 chat template.")
    finally:
        shutil.rmtree(work, ignore_errors=True)
    template = "ollama-llama3.2" if llama else "model"
    return Prepared(info, ollama_version, get_gpu_name_from_smi(), template)


async def _scan(
    engine: Engine,
    scan: Scan,
    llm_factory: Callable[..., Any] | None,
    meta_provider: Callable[..., dict[str, Any]] | None,
    timeout_s: float,
) -> str:
    """Run the preflight and the scan. Returns the final status."""
    make_model = llm_factory or _default_llm_factory
    llm = make_model(MODEL_NAME, NUM_CTX, get_settings().ollama_host, 0.0, 1234)
    try:
        if await preflight(llm):
            return "rejected"
    except ollama.ResponseError as exc:
        if exc.status_code != 400:  # 400: the template has no place for tools
            raise
        return "rejected"

    def show_progress(done: int, config: str) -> None:
        if done % 10 == 0:
            print(f"{done}/{scan.item_count} episodes ({config})", flush=True)

    try:
        await run_scan_configs(scan, llm_factory, meta_provider, engine=engine,
                               timeout_s=timeout_s, on_progress=show_progress)
    except ScanTimeoutError:
        return "timed_out"
    return "completed"


def run_worker_job(
    params: JobParams,
    token: str | None = None,
    *,
    prepare: Callable[[JobParams, str | None], Prepared] | None = None,
    llm_factory: Callable[..., Any] | None = None,
    meta_provider: Callable[..., dict[str, Any]] | None = None,
    engine: Engine | None = None,
    timeout_per_config_s: float = TIMEOUT_PER_CONFIG_S,
) -> dict[str, Any]:
    """Return the score card. Tests pass the scripted model in place of Ollama."""
    started, started_at = time.perf_counter(), utc_now_iso()
    prepared = (prepare or prepare_model)(params, token)
    info = prepared.info
    configs = SCAN_CONFIGS if params.improve else SCAN_CONFIGS[:1]
    repeats = 3 if params.full else 1
    scan = Scan(
        id=params.scan_id or uuid4().hex,
        mode="pytorch",
        status="running",
        target_label=f"hf:{info.repo}@{info.sha}",
        model_name=MODEL_NAME,
        hf_repo=info.repo,
        hf_revision_sha=info.sha,
        param_count=info.param_count,
        architecture=info.architecture,
        repeats=repeats,
        item_count=ITEMS_PER_CONFIG * len(configs) * repeats,
        configs_json=json.dumps(configs),
        runtime="ollama-import",
        ollama_version=prepared.ollama_version,
        chat_template=prepared.chat_template,
        started_at=started_at,
        **version_fields(),
    )
    engine = engine or create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    init_scan_db(engine)
    status = asyncio.run(
        _scan(engine, scan, llm_factory, meta_provider, timeout_per_config_s * len(configs))
    )
    scan.status = status
    scan.reject_reason = NO_NOTEBOOK_TOOL_CALL if status == "rejected" else None
    scan.finished_at = utc_now_iso()
    with Session(engine, expire_on_commit=False) as session:
        episodes = session.exec(select(ScanEpisode).where(ScanEpisode.scan_id == scan.id)).all()
        if episodes:
            scan.summary_json = json.dumps(build_summary(scan, episodes))
        session.add(scan)
        session.commit()
    return {
        **export_card(scan, episodes),
        "reject_reason": scan.reject_reason,
        "import_token": params.import_token,
        "gpu_name": prepared.gpu_name,
        "wall_time_s": round(time.perf_counter() - started, 1),
    }


def main() -> None:
    """Entry point of the notebook. A Hugging Face token comes only from HF_TOKEN."""
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo", required=True)
    parser.add_argument("--revision", required=True)
    parser.add_argument("--full", action="store_true")
    parser.add_argument("--scan-id", required=True)
    parser.add_argument("--import-token", required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    # Taken out of the environment, so that no child process sees it.
    token = os.environ.pop("HF_TOKEN", "") or None
    repo, _ = parse_link(args.repo)
    card = run_worker_job(
        JobParams(repo, args.revision, full=args.full, scan_id=args.scan_id,
                  import_token=args.import_token),
        token,
    )
    args.out.write_text(json.dumps(card), encoding="utf-8")
    print(f"Scan {card['status']} in {card['wall_time_s']:.0f} s. Card: {args.out}")


if __name__ == "__main__":
    main()
