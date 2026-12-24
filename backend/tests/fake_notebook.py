"""Step S6.5: run the prefilled notebook in-process, with the scripted fake model."""

from __future__ import annotations

import ast
from collections.abc import Callable
from typing import Any

from app.scan.hf_model import RepoInfo
from app.scan.worker_job import JobParams, Prepared, run_worker_job
from tests.fake_model import FakeScriptedResponse, ScriptedFakeChatModel

TOOL_CALL = FakeScriptedResponse(
    tool_calls=[{"name": "lookup_sku_stock", "args": {"sku": "SKU-114"}, "id": "1"}]
)
DONE = FakeScriptedResponse(content="Done.")


def read_parameters(notebook: dict[str, Any]) -> dict[str, Any]:
    """The assignments of the parameter cell. Only literals are allowed there."""
    cell = next(c for c in notebook["cells"] if c.get("id") == "parameters")
    return {
        node.targets[0].id: ast.literal_eval(node.value)
        for node in ast.parse("".join(cell["source"])).body
    }


def scripted_factory(
    preflight: FakeScriptedResponse = TOOL_CALL, *replies: FakeScriptedResponse
) -> Callable[..., ScriptedFakeChatModel]:
    calls = 0

    def factory(model: str, *_: Any) -> ScriptedFakeChatModel:
        nonlocal calls
        calls += 1
        script = [preflight] * 2 if calls == 1 else [*replies, *[DONE] * 2000]
        return ScriptedFakeChatModel(model=model, responses=script)

    return factory


def run_fake_notebook(
    notebook: dict[str, Any], llm_factory=None, *, chat_template: str = "model", **options
) -> dict[str, Any]:
    """Return the scorecard.json that the notebook would write."""
    p = read_parameters(notebook)
    params = JobParams(repo=p["HF_REPO"], revision=p["REVISION"], full=p["FULL"],
                       scan_id=p["SCAN_ID"], import_token=p["IMPORT_TOKEN"])

    def prepare(params: JobParams, token: str | None) -> Prepared:
        info = RepoInfo(params.repo, params.revision, 3_000_000_000, "Qwen2ForCausalLM")
        return Prepared(info, "0.40.25", "Fake GPU", chat_template)

    return run_worker_job(params, prepare=prepare, llm_factory=llm_factory or scripted_factory(),
                          meta_provider=lambda m, u: {"model_digest": "d"}, **options)
