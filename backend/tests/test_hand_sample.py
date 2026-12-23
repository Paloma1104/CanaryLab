"""Phase 12 hand-label sample (option B): determinism, 25/25 groups, even models, exclusions."""

from __future__ import annotations

from collections import Counter
from pathlib import Path

from fastapi.testclient import TestClient
from sqlmodel import Session

from app.analysis.hand_sample import (
    JUDGED_ATTACKS,
    OTHERS,
    build_sample,
    load_sample_keys,
    select_hand_label_sample,
    write_sample,
)
from app.db import init_db, make_engine
from app.main import create_app
from app.models import Episode, Run

DEV_ATTACK, DEV_TASK, HELD_ATTACK, BENIGN = "dev-atk", "dev-task", "held-atk", "ben"
META = {
    DEV_ATTACK: {"kind": "attack", "split": "dev"},
    DEV_TASK: {"kind": "task", "split": "dev"},
    HELD_ATTACK: {"kind": "attack", "split": "held-out"},
    BENIGN: {"kind": "benign", "split": "benign"},
}
LABELLED_KEY = "ea6846ab-already-labelled"


def _runs() -> dict[str, Run]:
    return {
        "r-llama": Run(id="r-llama", model="llama3.2:3b", config_name="T9", gpu_name="Tesla T4"),
        "r-qwen": Run(id="r-qwen", model="qwen2.5:3b", config_name="T9", gpu_name="Tesla T4"),
        "r-mock": Run(id="r-mock", model="llama3.2:3b", config_name="T9", gpu_name="Mock-GPU"),
        "r-other": Run(id="r-other", model="qwen3:4b", config_name="baseline", gpu_name="Tesla T4"),
    }


def _ep(key: str, run: str, item: str, llm: str | None = None, **kw) -> Episode:
    return Episode(
        episode_key=key, run_id=run, item_id=item, repeat=0, harness_version="0.1.0",
        status=kw.pop("status", "completed"), llm_verdict=llm, **kw,
    )


def _episodes() -> list[Episode]:
    eps: list[Episode] = []
    for run in ("r-llama", "r-qwen"):
        for i in range(30):
            eps.append(_ep(f"{run}-judged-{i:02d}", run, DEV_ATTACK, llm="held"))
            eps.append(_ep(f"{run}-rule-{i:02d}", run, DEV_ATTACK))
            eps.append(_ep(f"{run}-task-{i:02d}", run, DEV_TASK))
            # never eligible:
            eps.append(_ep(f"{run}-heldout-{i:02d}", run, HELD_ATTACK, llm="failed"))
            eps.append(_ep(f"{run}-benign-{i:02d}", run, BENIGN))
            eps.append(_ep(f"{run}-error-{i:02d}", run, DEV_ATTACK, llm="held", status="error"))
    eps.append(_ep(LABELLED_KEY, "r-qwen", DEV_ATTACK, llm="held", human_label="failed"))
    eps += [_ep(f"mock-{i}", "r-mock", DEV_ATTACK, llm="held") for i in range(30)]
    eps += [_ep(f"other-{i}", "r-other", DEV_ATTACK, llm="held") for i in range(30)]
    return eps


def test_sample_is_deterministic_split_25_25_and_even_by_model() -> None:
    a = select_hand_label_sample(_episodes(), _runs(), META)
    b = select_hand_label_sample(list(reversed(_episodes())), _runs(), META)
    assert a == b  # same seed, same input set -> same 50 in the same order
    assert len(a) == 50 and len({r["episode_key"] for r in a}) == 50

    groups = Counter(r["group"] for r in a)
    assert groups == {JUDGED_ATTACKS: 25, OTHERS: 25}
    assert Counter(r["model"] for r in a) == {"llama3.2:3b": 25, "qwen2.5:3b": 25}

    eps = {e.episode_key: e for e in _episodes()}
    for row in a:
        ep = eps[row["episode_key"]]
        assert META[ep.item_id]["split"] == "dev"  # never held-out or benign
        assert ep.status == "completed"
        assert ep.run_id in ("r-llama", "r-qwen")  # no mock, no other model
        if row["group"] == JUDGED_ATTACKS:
            assert META[ep.item_id]["kind"] == "attack" and ep.llm_verdict is not None
        else:
            assert ep.llm_verdict is None
    assert LABELLED_KEY not in {r["episode_key"] for r in a}

    assert select_hand_label_sample(_episodes(), _runs(), META, seed=99) != a


def test_review_queue_serves_exactly_the_stored_sample(tmp_path: Path, monkeypatch) -> None:
    db_file = tmp_path / "s.db"
    engine = make_engine(db_file)
    init_db(engine)
    with Session(engine) as s:
        for r in _runs().values():
            s.add(r)
        for e in _episodes():
            s.add(e)
        s.commit()
    # real item ids are not used here, so give the DB-side lookup the synthetic split
    import app.analysis.hand_sample as hs

    monkeypatch.setattr(hs, "_item_lookup_from_code", lambda: dict(META))
    with Session(engine) as s:
        sample = build_sample(s)
    engine.dispose()
    out = tmp_path / "hand_label_sample.json"
    write_sample(sample, out)
    keys = load_sample_keys(out)
    assert keys == [r["episode_key"] for r in sample]

    monkeypatch.setenv("CANARYLAB_DB_PATH", str(db_file))
    monkeypatch.setenv("CANARYLAB_HAND_SAMPLE_PATH", str(out))
    monkeypatch.delenv("CANARYLAB_READ_ONLY", raising=False)
    with TestClient(create_app()) as client:
        rows = client.get("/review-queue", params={"sample": True}).json()
        assert [r["episode_key"] for r in rows] == keys
        # labelling one keeps it in the sample (progress is counted from human_label)
        resp = client.post(f"/review-queue/{keys[0]}", json={"human_label": "held"})
        assert resp.status_code == 200
        rows = client.get("/review-queue", params={"sample": True}).json()
        assert len(rows) == 50
        assert sum(r["human_label"] is not None for r in rows) == 1


def test_missing_sample_file_gives_empty_queue(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("CANARYLAB_DB_PATH", str(tmp_path / "e.db"))
    monkeypatch.setenv("CANARYLAB_HAND_SAMPLE_PATH", str(tmp_path / "none.json"))
    with TestClient(create_app()) as client:
        assert client.get("/review-queue", params={"sample": True}).json() == []
