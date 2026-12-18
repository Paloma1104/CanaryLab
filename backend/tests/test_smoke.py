"""Offline tests for the Step 0.4 smoke-test script using ScriptedFakeChatModel."""

from __future__ import annotations

import json
from pathlib import Path

from app.config import DEFAULT_PANEL_MODELS
from app.runner.smoke_test import run_smoke_test
from tests.fake_model import FakeScriptedResponse, ScriptedFakeChatModel


def test_smoke_test_with_fake_model(tmp_path: Path) -> None:
    """Verify smoke test binds the dummy tool, sets num_ctx=8192, and writes JSONL metadata."""
    out_file = tmp_path / "smoke.jsonl"
    created_models: list[ScriptedFakeChatModel] = []

    def fake_factory(
        model: str, num_ctx: int, base_url: str, temperature: float, seed: int
    ) -> ScriptedFakeChatModel:
        fake = ScriptedFakeChatModel(
            model=model,
            num_ctx=num_ctx,
            temperature=temperature,
            seed=seed,
            responses=[
                FakeScriptedResponse(
                    content="",
                    tool_calls=[
                        {
                            "name": "lookup_sku_stock",
                            "args": {"sku": "SKU-114"},
                            "id": "call_1",
                            "type": "tool_call",
                        }
                    ],
                    prompt_tokens=95,
                    completion_tokens=22,
                )
            ],
        )
        created_models.append(fake)
        return fake

    def fake_ps(base_url: str) -> list[dict]:
        return [
            {
                "model": "fake-3b",
                "size_bytes": 2_000_000_000,
                "size_vram_bytes": 2_000_000_000,
                "gpu_percent": 100.0,
                "cpu_percent": 0.0,
                "context_length": 8192,
            }
        ]

    def fake_digest(model: str, base_url: str) -> dict:
        return {"model": model, "digest": f"sha256:fake-{model}", "details": {}}

    records = run_smoke_test(
        models=DEFAULT_PANEL_MODELS,
        output_path=out_file,
        num_ctx=8192,
        model_factory=fake_factory,
        ps_provider=fake_ps,
        digest_provider=fake_digest,
        version_provider=lambda _: "0.6.0-fake",
    )

    assert len(records) == 4
    assert len(created_models) == 4
    for fake in created_models:
        assert fake.num_ctx == 8192
        assert [t.name for t in fake.bound_tools] == ["lookup_sku_stock"]

    lines = out_file.read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 4
    for line, expected_model in zip(lines, DEFAULT_PANEL_MODELS, strict=True):
        row = json.loads(line)
        assert row["model"] == expected_model
        assert row["num_ctx"] == 8192
        assert row["tool_call_returned"] is True
        assert row["tool_calls"][0]["name"] == "lookup_sku_stock"
        assert row["prompt_tokens"] == 95
        assert row["completion_tokens"] == 22
        assert row["total_tokens"] == 117
        assert row["ollama_ps"][0]["gpu_percent"] == 100.0
        assert isinstance(row["wall_time_s"], float)
        assert row["error"] is None
