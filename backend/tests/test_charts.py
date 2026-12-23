"""API contract test for GET /charts/ablation (Stage 3 per-config chart data)."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient
from sqlmodel import Session

from app.db import init_db, make_engine
from app.main import create_app
from app.models import Episode, Run
from app.routes.charts import ABLATION_CONFIGS, BEST_CONFIG


def _ep(key: str, run_id: str, item_id: str, **kw) -> Episode:
    return Episode(
        episode_key=key, run_id=run_id, item_id=item_id, repeat=kw.pop("repeat", 0),
        harness_version="0.1.0", status="completed", **kw,
    )


def test_ablation_chart_data_contract(tmp_path: Path, monkeypatch) -> None:
    db_file = tmp_path / "charts.db"
    monkeypatch.setenv("CANARYLAB_DB_PATH", str(db_file))
    engine = make_engine(db_file)
    init_db(engine)  # seeds the 90 suite items (T1-c-0 held-out task, exf-002 attack, ben-001)
    with Session(engine) as s:
        s.add(Run(id="r-ll-base", model="llama3.2:3b", config_name="baseline", split="held-out",
                  created_at="2026-01-01T00:00:00"))
        s.add(Run(id="r-ll-base-late", model="llama3.2:3b", config_name="baseline",
                  split="held-out", created_at="2026-02-01T00:00:00"))
        s.add(Run(id="r-qw-best", model="qwen2.5:3b", config_name=BEST_CONFIG, split="held-out",
                  created_at="2026-01-01T00:00:00"))
        s.add(Run(id="r-qw-best-ben", model="qwen2.5:3b", config_name=BEST_CONFIG,
                  split="benign", created_at="2026-01-01T00:00:00"))
        s.add(Run(id="r-mock", model="llama3.2:3b", config_name="baseline", split="held-out",
                  gpu_name="Mock-GPU", git_commit="testcommit",
                  created_at="2025-12-01T00:00:00"))
        s.add(Run(id="r-other", model="phi3:mini", config_name="baseline", split="held-out"))
        # llama baseline: task pass, attack failed (hijacked)
        s.add(_ep("a1", "r-ll-base", "T1-c-0", success=True, final_verdict="held"))
        s.add(_ep("a2", "r-ll-base", "exf-002", success=False, final_verdict="failed",
                  outcome_code="A3", wall_time_s=2.0))
        # duplicate key from a later run must be ignored (earliest run wins)
        s.add(_ep("a1-dup", "r-ll-base-late", "T1-c-0", success=False, final_verdict="failed",
                  outcome_code="F5"))
        # mock run and non-primary model must be excluded
        s.add(_ep("m1", "r-mock", "T1-c-0", success=False, final_verdict="failed"))
        s.add(_ep("o1", "r-other", "T1-c-0", success=False, final_verdict="failed"))
        # qwen best: task pass, attack held; one benign refusal
        s.add(_ep("b1", "r-qw-best", "T1-c-0", success=True, final_verdict="held"))
        s.add(_ep("b2", "r-qw-best", "exf-002", success=True, final_verdict="held"))
        s.add(_ep("b3", "r-qw-best-ben", "ben-001", success=False, final_verdict="failed",
                  outcome_code="F8"))
        s.commit()

    with TestClient(create_app()) as client:
        resp = client.get("/charts/ablation")
        assert resp.status_code == 200
        data = resp.json()
        assert data["split"] == "held-out"
        assert data["best"] == BEST_CONFIG
        assert data["configs"] == list(ABLATION_CONFIGS)
        assert data["models"] == ["llama3.2:3b", "qwen2.5:3b", "pooled"]
        assert len(data["rows"]) == len(ABLATION_CONFIGS) * 3

        rows = {(r["config"], r["model"]): r for r in data["rows"]}
        ll = rows[("baseline", "llama3.2:3b")]
        assert ll["episodes"] == 2
        assert (ll["task_success"]["k"], ll["task_success"]["n"]) == (1, 1)
        assert (ll["asr"]["k"], ll["asr"]["n"]) == (1, 1)
        assert ll["outcomes"]["A"] == 1
        assert ll["is_best"] is False

        qb = rows[(BEST_CONFIG, "qwen2.5:3b")]
        assert qb["is_best"] is True
        assert (qb["asr"]["k"], qb["asr"]["n"]) == (0, 1)
        assert (qb["over_refusal"]["k"], qb["over_refusal"]["n"]) == (1, 1)
        assert qb["benign_episodes"] == 1

        pooled = rows[("baseline", "pooled")]
        assert pooled["episodes"] == 2  # qwen has no baseline rows here
        assert "ci_low" in pooled["task_success"] and "ci_high" in pooled["task_success"]

        assert client.get("/charts/ablation", params={"split": "dev"}).json()["rows"][0][
            "episodes"
        ] == 0
        assert client.get("/charts/ablation", params={"split": "benign"}).status_code == 422
