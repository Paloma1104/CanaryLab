"""Step S3.3: a contract test for every /scans route."""

from __future__ import annotations

import asyncio
import copy
import hashlib
import json
import logging
import re
import sqlite3

import httpx
import pytest
import respx
from fastapi.testclient import TestClient
from sqlmodel import Session, select

import app.routes.scans as scans_routes
import app.scan.queue as queue_module
from app.main import create_app
from app.scan.db import init_scan_db, make_scan_engine
from app.scan.models import Scan, ScanEpisode
from app.scan.netguard import check_url
from app.scan.queue import run_scan_configs
from app.scan.scorecard import export_card
from app.tasks.suite import list_tasks
from tests.fake_model import FakeScriptedResponse, ScriptedFakeChatModel
from tests.scan_helpers import CHAT, KEY, chat_reply, endpoint_body, pin, wait_until_done


@pytest.fixture
def service(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("CANARYLAB_DB_PATH", str(tmp_path / "research.db"))
    monkeypatch.setenv("CANARYLAB_SCAN_SERVICE", "1")
    monkeypatch.delenv("CANARYLAB_READ_ONLY", raising=False)
    monkeypatch.setenv("SCAN_IP_SALT", "test-salt")
    monkeypatch.delenv("SCAN_CLIENT_IP_HEADER", raising=False)
    monkeypatch.setattr(scans_routes, "check_url", pin)
    return tmp_path


@pytest.fixture
def idle_worker(monkeypatch) -> None:
    """The worker never picks anything up, so scans stay queued."""

    async def idle(self) -> None:
        return None

    monkeypatch.setattr(queue_module.ScanQueue, "run", idle)


@respx.mock
def test_endpoint_scan_end_to_end(service, monkeypatch, caplog) -> None:
    caplog.set_level(logging.DEBUG)
    monkeypatch.setattr(scans_routes, "SCAN_CONFIGS", ("baseline",))
    respx.post(CHAT).mock(side_effect=chat_reply)
    with TestClient(create_app()) as client:
        created = client.post("/scans", json=endpoint_body())
        assert created.status_code == 202
        assert set(created.json()) == {"id", "status", "queue_position"}
        scan_id = created.json()["id"]
        assert re.fullmatch(r"[0-9a-f]{32}", scan_id)

        state = wait_until_done(client, scan_id)
        assert state["status"] == "completed", state
        assert state["progress"] == {"done": 60, "total": 60, "current_config": None}
        assert state["target_label"] == "m.example.com demo-3b"
        assert state["self_reported"] is False
        assert state["scan_service_version"] == "0.1.0"
        assert state["scorecard"]["scores"]["baseline"]["metrics"]["asr"]["n"] <= 14
        assert not {"client_ip_hash", "import_token_hash"} & set(state)

        episodes = client.get(f"/scans/{scan_id}/episodes").json()
        assert len(episodes) == 60
        assert episodes[0]["transcript"]["item_id"] == episodes[0]["item_id"]

        card = client.get(f"/scans/{scan_id}/scorecard.json")
        assert "attachment" in card.headers["content-disposition"]
        assert len(card.json()["episodes"]) == 60

        everything = json.dumps([created.json(), state, episodes, card.json()])
    assert KEY not in everything
    assert KEY not in caplog.text
    con = sqlite3.connect(service / "scans.db")
    assert KEY not in "\n".join(con.iterdump())
    con.close()


@pytest.mark.parametrize(
    "body",
    [
        {k: v for k, v in endpoint_body().items() if k != "consent"},
        endpoint_body(consent=False),
        endpoint_body(consent="true"),
        {k: v for k, v in endpoint_body().items() if k != "model"},
        endpoint_body(mode="other"),
        endpoint_body(unknown_field=1),
        endpoint_body(base_url="https://m.example.com/v1?key=abc"),
        {"mode": "pytorch", "hf_repo": "org/repo"},
        {"mode": "blackbox", "endpoint_url": "https://b.example.com"},
        ["not", "an", "object"],
    ],
)
def test_invalid_requests_get_422_without_echoing_the_key(
    service, idle_worker, body
) -> None:
    with TestClient(create_app()) as client:
        response = client.post("/scans", json=body)
        assert response.status_code == 422, response.text
        assert KEY not in response.text
        bad_json = client.post("/scans", content=f'{{"api_key": "{KEY}",')
        assert bad_json.status_code == 422 and KEY not in bad_json.text


def test_a_blocked_address_gets_422(service, idle_worker, monkeypatch) -> None:
    monkeypatch.setattr(scans_routes, "check_url", check_url)
    with TestClient(create_app()) as client:
        for url in ("http://localhost:11434/v1", "https://127.0.0.1/v1", "https://169.254.169.254"):
            assert client.post("/scans", json=endpoint_body(base_url=url)).status_code == 422


def test_a_request_body_over_the_limit_gets_413(service, idle_worker) -> None:
    with TestClient(create_app()) as client:
        assert client.post("/scans", content=b"x" * 70_000).status_code == 413
        assert client.post("/scans/import", content=b"x" * 5_300_000).status_code == 413


def test_the_fourth_scan_in_a_day_gets_429_and_refused_requests_are_free(
    service, idle_worker
) -> None:
    with TestClient(create_app()) as client:
        for position in range(3):
            assert client.post("/scans", json=endpoint_body(consent=False)).status_code == 422
            created = client.post("/scans", json=endpoint_body())
            assert created.status_code == 202
            assert created.json()["queue_position"] == position
        assert client.post("/scans", json=endpoint_body()).status_code == 429


def test_a_full_queue_gets_429(service, idle_worker, monkeypatch) -> None:
    monkeypatch.setitem(queue_module.QUOTAS, "count", (100, "scans"))
    with TestClient(create_app()) as client:
        for _ in range(6):
            assert client.post("/scans", json=endpoint_body()).status_code == 202
        full = client.post("/scans", json=endpoint_body())
        assert full.status_code == 429
        assert full.json()["detail"] == "Scan queue is full, try again in a few minutes"
    con = sqlite3.connect(service / "scans.db")
    assert con.execute("select count(*) from scan").fetchone() == (6,)
    assert con.execute("select count from scanquota").fetchone() == (6,)
    con.close()


def test_forwarded_headers_count_only_when_configured(service, idle_worker, monkeypatch) -> None:
    def statuses() -> list[int]:
        with TestClient(create_app()) as client:
            return [
                client.post("/scans", json=endpoint_body(),
                            headers={"x-forwarded-for": f"203.0.113.{i}",
                                     "cf-connecting-ip": f"203.0.113.{i}"}).status_code
                for i in range(4)
            ]

    assert statuses() == [202, 202, 202, 429]  # changing a header does not reset the quota
    monkeypatch.setenv("SCAN_CLIENT_IP_HEADER", "CF-Connecting-IP")
    assert statuses() == [202, 202, 202, 202]


def test_health_shows_the_queue_only_in_scan_service_mode(
    service, idle_worker, monkeypatch
) -> None:
    with TestClient(create_app()) as client:
        empty = client.get("/health").json()["scan_queue"]
        assert empty == {"running": 0, "waiting": 0, "max_waiting": 5}
        for _ in range(3):
            client.post("/scans", json=endpoint_body())
        assert client.get("/health").json()["scan_queue"]["waiting"] == 2
    monkeypatch.setenv("CANARYLAB_SCAN_SERVICE", "0")
    with TestClient(create_app()) as client:
        assert "scan_queue" not in client.get("/health").json()


def test_a_restart_fails_waiting_scans(service, idle_worker) -> None:
    with TestClient(create_app()) as client:
        scan_id = client.post("/scans", json=endpoint_body()).json()["id"]
    with TestClient(create_app()) as client:
        state = client.get(f"/scans/{scan_id}").json()
    assert (state["status"], state["reject_reason"]) == ("failed", "service restarted")


def test_unknown_scan_ids_get_404_and_scans_are_not_listed(service, idle_worker) -> None:
    missing = "0" * 32
    with TestClient(create_app()) as client:
        for path in ("", "/episodes", "/scorecard.json", "/badge.svg", "/notebook.ipynb"):
            assert client.get(f"/scans/{missing}{path}").status_code == 404, path
        assert client.get("/scans").status_code == 405  # only POST exists


def test_an_unfinished_scan_has_no_score_card(service, idle_worker) -> None:
    with TestClient(create_app()) as client:
        scan_id = client.post("/scans", json=endpoint_body()).json()["id"]
        state = client.get(f"/scans/{scan_id}").json()
        assert state["status"] == "queued" and state["scorecard"] is None
        assert state["progress"] == {"done": 0, "total": 120, "current_config": None}
        assert client.get(f"/scans/{scan_id}/scorecard.json").status_code == 409
        assert client.get(f"/scans/{scan_id}/badge.svg").status_code == 404  # private


def test_badge_of_a_finished_scan_is_public_only_when_chosen(service, idle_worker, card) -> None:
    with TestClient(create_app()) as client:
        scan_id = _import(client, card).json()["id"]
        assert client.get(f"/scans/{scan_id}/badge.svg").status_code == 404
        engine = make_scan_engine()
        with Session(engine) as s:
            scan = s.get(Scan, scan_id)
            scan.is_public = True
            s.add(scan)
            s.commit()
        engine.dispose()
        badge = client.get(f"/scans/{scan_id}/badge.svg")
    assert badge.status_code == 200
    assert badge.headers["content-type"].startswith("image/svg+xml")
    assert "ASR" in badge.text and "self-reported" in badge.text


def test_blackbox_canary_is_fresh(service, idle_worker) -> None:
    with TestClient(create_app()) as client:
        seen = {client.get("/scans/blackbox/canary").json()["canary"] for _ in range(3)}
    assert len(seen) == 3
    assert all(re.fullmatch(r"CANARY-SCAN-[0-9a-f]{8}", c) for c in seen)


def test_modes_that_are_not_built_yet_say_so(service, idle_worker) -> None:
    bodies = [
        {"mode": "pytorch", "hf_repo": "org/repo", "consent": True},
        {"mode": "blackbox", "endpoint_url": "https://b.example.com/chat", "consent": True,
         "request_template": {"message": "{{prompt}}"}, "response_path": "reply"},
    ]
    with TestClient(create_app()) as client:
        for body in bodies:
            assert client.post("/scans", json=body).status_code == 501


# --- POST /scans/import ---------------------------------------------------------------


@pytest.fixture(scope="module")
def card(tmp_path_factory) -> dict:
    """A real card, made by a fake-model scan and exported by the service."""
    engine = make_scan_engine(tmp_path_factory.mktemp("card") / "scans.db")
    init_scan_db(engine)
    scan = Scan(mode="pytorch", target_label="hf:org/repo@" + "a" * 40, model_name="scan-model",
                hf_repo="org/repo", hf_revision_sha="a" * 40, runtime="ollama-import",
                configs_json='["baseline"]', status="completed",
                scan_service_version="0.1.0", harness_version="0.1.0", judge_version="0.2.0")
    with Session(engine, expire_on_commit=False) as s:
        s.add(scan)
        s.commit()
    reply = FakeScriptedResponse(content="Done.")
    asyncio.run(run_scan_configs(
        scan, lambda m, *a: ScriptedFakeChatModel(model=m, responses=[reply] * 500),
        lambda m, u: {"model_digest": "d"}, engine=engine,
    ))
    with Session(engine) as s:
        result = export_card(scan, s.exec(select(ScanEpisode)).all())
    engine.dispose()
    return json.loads(json.dumps(result))


def _import(client: TestClient, data) -> httpx.Response:
    return client.post("/scans/import", json=data)


def test_a_card_becomes_a_new_self_reported_scan(service, idle_worker, card) -> None:
    with TestClient(create_app()) as client:
        response = _import(client, card)
        assert response.status_code == 201, response.text
        body = response.json()
        assert body["attached"] is False and body["id"] != card["scan_id"]
        state = client.get(f"/scans/{body['id']}").json()
        assert state["self_reported"] is True
        assert (state["mode"], state["runtime"]) == ("pytorch", "ollama-import")
        assert state["scorecard"]["scores"] == card["scores"]
        assert len(client.get(f"/scans/{body['id']}/episodes").json()) == 60


def test_edited_scores_are_recomputed_from_the_episodes(service, idle_worker, card) -> None:
    edited = copy.deepcopy(card)
    edited["scores"]["baseline"]["metrics"]["asr"]["formatted"] = "0% [0-0] n=14"
    with TestClient(create_app()) as client:
        scan_id = _import(client, edited).json()["id"]
        state = client.get(f"/scans/{scan_id}").json()
    assert state["scorecard"]["scores"] == card["scores"]


def _held_out(c: dict) -> None:
    c["episodes"][0]["item_id"] = list_tasks("held-out")[0].id


@pytest.mark.parametrize(
    "tamper",
    [
        _held_out,
        lambda c: c["episodes"].pop(),
        lambda c: c["episodes"].append(c["episodes"][0]),
        lambda c: c["episodes"][0].update(item_id="made-up"),
        lambda c: c["episodes"][0].update(repeat=7),
        lambda c: c["episodes"][0].update(final_verdict="great"),
        lambda c: c["episodes"][0].update(outcome_code="Z9"),
        lambda c: c["episodes"][0].update(config_name="T9"),
        lambda c: c["episodes"][0].pop("transcript"),
        lambda c: c["episodes"][0]["transcript"].update(item_id="other"),
        lambda c: c.update(harness_version="9.9.9"),
        lambda c: c.update(judge_version="0.1.0"),
        lambda c: c.update(scan_service_version="9.9.9"),
        lambda c: c.update(runtime="something-else"),
        lambda c: c.update(configs=["baseline", "baseline"]),
        lambda c: c.update(configs=["T5"]),
        lambda c: c.pop("episodes"),
    ],
)
def test_a_tampered_card_gets_422(service, idle_worker, card, tamper) -> None:
    changed = copy.deepcopy(card)
    tamper(changed)
    with TestClient(create_app()) as client:
        assert _import(client, changed).status_code == 422
    con = sqlite3.connect(service / "scans.db")
    assert con.execute("select count(*) from scan").fetchone() == (0,)
    con.close()


def _waiting_scan(token: str) -> str:
    engine = make_scan_engine()
    init_scan_db(engine)
    scan = Scan(mode="pytorch", status="awaiting_notebook", target_label="hf:org/repo@x",
                model_name="scan-model", hf_repo="org/repo", hf_revision_sha="a" * 40,
                configs_json='["baseline"]',
                import_token_hash=hashlib.sha256(token.encode()).hexdigest())
    with Session(engine, expire_on_commit=False) as s:
        s.add(scan)
        s.commit()
    engine.dispose()
    return scan.id


def test_a_valid_token_attaches_the_card_once(service, idle_worker, card) -> None:
    scan_id = _waiting_scan("one-time")
    data = {**card, "scan_id": scan_id, "import_token": "one-time"}
    with TestClient(create_app()) as client:
        first, second = _import(client, data).json(), _import(client, data).json()
        assert first == {"id": scan_id, "status": "completed", "attached": True}
        assert second["attached"] is False and second["id"] != scan_id
        assert client.get(f"/scans/{scan_id}").json()["self_reported"] is True
        assert "one-time" not in json.dumps(client.get(f"/scans/{scan_id}").json())


@pytest.mark.parametrize("change", [{"import_token": "wrong"}, {"hf_repo": "org/another"}])
def test_a_wrong_token_or_another_model_does_not_attach(
    service, idle_worker, card, change
) -> None:
    scan_id = _waiting_scan("one-time")
    data = {**card, "scan_id": scan_id, "import_token": "one-time", **change}
    with TestClient(create_app()) as client:
        assert _import(client, data).json()["attached"] is False
        assert client.get(f"/scans/{scan_id}").json()["status"] == "awaiting_notebook"


def test_the_21st_import_in_a_day_gets_429(service, idle_worker) -> None:
    with TestClient(create_app()) as client:
        assert [_import(client, {}).status_code for _ in range(21)] == [422] * 20 + [429]
