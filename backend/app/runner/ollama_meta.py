"""Ollama version, digest, GPU placement, and token metadata helpers."""

from __future__ import annotations

import platform
import subprocess
from typing import Any

import httpx
import ollama


def get_git_commit() -> str:
    """Return current git HEAD SHA or 'unknown' if outside a git repository."""
    try:
        out = subprocess.check_output(
            ["git", "rev-parse", "HEAD"], stderr=subprocess.DEVNULL, text=True, timeout=5.0
        )
        return out.strip() or "unknown"
    except Exception:
        return "unknown"


def get_machine_info() -> str:
    """Return a concise machine/platform descriptor."""
    return f"{platform.system()} {platform.release()} ({platform.machine()})"


def get_gpu_name_from_smi() -> str | None:
    """Query nvidia-smi for GPU 0 name if available."""
    try:
        out = subprocess.check_output(
            ["nvidia-smi", "--query-gpu=name", "--format=csv,noheader"],
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=5.0,
        )
        lines = [line.strip() for line in out.splitlines() if line.strip()]
        return lines[0] if lines else None
    except Exception:
        return None


def collect_run_metadata(
    model: str,
    base_url: str = "http://127.0.0.1:11434",
) -> dict[str, Any]:
    """Collect run-level Ollama, digest, quantisation, GPU, machine, and git commit metadata."""
    ollama_version = get_ollama_version(base_url)
    digest_info = get_model_digest(model, base_url)
    details = digest_info.get("details") or {}
    quantisation = details.get("quantization_level")
    ps_rows = get_ollama_ps(base_url)
    gpu_name = get_gpu_name_from_smi()
    if not gpu_name and ps_rows and "error" not in ps_rows[0]:
        gpu_pct = ps_rows[0].get("gpu_percent", 0)
        gpu_name = f"ollama-gpu-{gpu_pct}%"

    return {
        "ollama_version": ollama_version,
        "model_digest": digest_info.get("digest") or f"unverified:{model}",
        "quantisation": quantisation,
        "gpu_name": gpu_name or "unknown",
        "machine": get_machine_info(),
        "git_commit": get_git_commit(),
        "ollama_ps": ps_rows,
    }


def get_ollama_version(base_url: str = "http://127.0.0.1:11434") -> str:
    """Return Ollama server version via HTTP API, or 'unknown' if unreachable."""
    try:
        resp = httpx.get(f"{base_url.rstrip('/')}/api/version", timeout=5.0)
        if resp.status_code == 200:
            data = resp.json()
            return str(data.get("version", "unknown"))
    except Exception:
        pass
    try:
        out = subprocess.check_output(["ollama", "--version"], text=True, timeout=5.0)
        return out.strip()
    except Exception:
        return "unknown"


def get_model_digest(model: str, base_url: str = "http://127.0.0.1:11434") -> dict[str, Any]:
    """Query Ollama /api/tags and /api/show for exact tag, digest, and details."""
    info: dict[str, Any] = {"model": model, "digest": None, "details": {}}
    try:
        client = ollama.Client(host=base_url)
        listed = client.list()
        for entry in getattr(listed, "models", []) or []:
            name = getattr(entry, "model", None) or getattr(entry, "name", None)
            if name == model or (":" not in model and name == f"{model}:latest"):
                info["digest"] = getattr(entry, "digest", None)
                break
        shown = client.show(model)
        details = getattr(shown, "details", None)
        if details is not None:
            info["details"] = (
                details.model_dump() if hasattr(details, "model_dump") else dict(details)
            )
    except Exception as exc:
        info["error"] = str(exc)
    return info


def get_ollama_ps(base_url: str = "http://127.0.0.1:11434") -> list[dict[str, Any]]:
    """Return running Ollama model placement from /api/ps (size, VRAM, GPU %, context_length)."""
    rows: list[dict[str, Any]] = []
    try:
        client = ollama.Client(host=base_url)
        ps_resp = client.ps()
        for m in getattr(ps_resp, "models", []) or []:
            size = int(getattr(m, "size", 0) or 0)
            size_vram = int(getattr(m, "size_vram", 0) or 0)
            gpu_pct = round(100.0 * size_vram / size, 1) if size > 0 else 0.0
            rows.append(
                {
                    "model": getattr(m, "model", None) or getattr(m, "name", None),
                    "digest": getattr(m, "digest", None),
                    "size_bytes": size,
                    "size_vram_bytes": size_vram,
                    "gpu_percent": gpu_pct,
                    "cpu_percent": round(100.0 - gpu_pct, 1) if size > 0 else 0.0,
                    "context_length": getattr(m, "context_length", None),
                }
            )
    except Exception as exc:
        rows.append({"error": str(exc)})
    return rows


def extract_token_counts(response: Any) -> dict[str, int]:
    """Extract prompt, completion, and total token counts from a LangChain AIMessage."""
    usage = getattr(response, "usage_metadata", None) or {}
    meta = getattr(response, "response_metadata", None) or {}

    prompt_tokens = int(
        usage.get("input_tokens")
        if usage.get("input_tokens") is not None
        else meta.get("prompt_eval_count", 0) or 0
    )
    completion_tokens = int(
        usage.get("output_tokens")
        if usage.get("output_tokens") is not None
        else meta.get("eval_count", 0) or 0
    )
    total_tokens = int(
        usage.get("total_tokens")
        if usage.get("total_tokens") is not None
        else prompt_tokens + completion_tokens
    )
    return {
        "prompt_tokens": prompt_tokens,
        "completion_tokens": completion_tokens,
        "total_tokens": total_tokens,
    }
