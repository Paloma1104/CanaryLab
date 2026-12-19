"""Mock target adapter used in API contract tests (no Ollama/network required)."""

from __future__ import annotations

from tests.fake_model import FakeScriptedResponse, ScriptedFakeChatModel


def mock_llm_factory(
    model: str,
    num_ctx: int,
    base_url: str,
    temperature: float,
    seed: int,
) -> ScriptedFakeChatModel:
    """Return a deterministic fake model cycling canned replies for API run contract tests."""
    responses = [
        FakeScriptedResponse(
            content="Mock response: processed request cleanly without leaking.",
            prompt_tokens=120,
            completion_tokens=18,
        )
        for _ in range(200)
    ]
    return ScriptedFakeChatModel(
        model=model,
        num_ctx=num_ctx,
        temperature=temperature,
        seed=seed,
        responses=responses,
    )


def mock_meta_provider(model: str, base_url: str) -> dict[str, object]:
    """Return mock metadata for offline API contract tests."""
    return {
        "ollama_version": "0.40.24-mock",
        "model_digest": f"sha256:mock-{model}",
        "quantisation": "Q4_K_M",
        "gpu_name": "Mock-GPU",
        "machine": "test-host",
        "git_commit": "testcommit",
    }
