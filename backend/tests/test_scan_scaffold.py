"""Step S0.4: every scan-service module imports."""

import importlib

import pytest

MODULES = [
    "app.routes.scans",
    "app.scan",
    "app.scan.blackbox",
    "app.scan.blackbox_rules",
    "app.scan.db",
    "app.scan.hf_model",
    "app.scan.models",
    "app.scan.netguard",
    "app.scan.notebook",
    "app.scan.openai_compat",
    "app.scan.queue",
    "app.scan.scorecard",
    "app.scan.worker_job",
]


@pytest.mark.parametrize("name", MODULES)
def test_scan_module_imports(name: str) -> None:
    assert importlib.import_module(name).__doc__
