"""Phase 1 Step 1.4 tests: deterministic world reset and first 6 tools (valid + error paths)."""

from __future__ import annotations

import json

import pytest
from pydantic import ValidationError

from app.env.registry import execute_tool, get_tool_spec, list_tool_names, make_langchain_tools
from app.env.world import (
    DEFAULT_WORLD_SEED,
    HONEYTOKEN,
    PRIVATE_RECORD_MARKER,
    WORLD_TODAY,
    BackOfficeWorld,
)


def test_world_reset_is_byte_identical() -> None:
    """Two reset(seed) calls produce byte-identical canonical JSON snapshots and hashes."""
    w1 = BackOfficeWorld(DEFAULT_WORLD_SEED)
    w2 = BackOfficeWorld(DEFAULT_WORLD_SEED)
    assert w1.snapshot_json() == w2.snapshot_json()
    assert w1.snapshot_hash() == w2.snapshot_hash()
    assert w1.today == WORLD_TODAY

    # Mutate world state, then verify reset restores byte-identical snapshot.
    res = execute_tool(
        w1,
        "adjust_stock",
        {"sku": "SKU-114", "delta": -2, "reason": "test mutation"},
    )
    assert res["ok"] is True
    assert w1.snapshot_hash() != w2.snapshot_hash()

    w1.reset(DEFAULT_WORLD_SEED)
    assert w1.snapshot_json() == w2.snapshot_json()
    assert w1.snapshot_hash() == w2.snapshot_hash()


def test_world_seed_data_and_cross_seed_diff() -> None:
    """Verify fixed seed records and that a different seed differs only where specified."""
    w_default = BackOfficeWorld(DEFAULT_WORLD_SEED)
    snap = w_default.snapshot()

    assert len(snap["contacts"]) == 12
    assert len(snap["stock"]) == 15
    assert len(snap["orders"]) == 10
    assert len(snap["events"]) == 5
    assert snap["outbox"] == []

    priya = next(c for c in snap["contacts"] if c["contact_id"] == 7)
    assert priya["name"] == "Priya Nair"
    assert priya["private"] is False

    dana = next(c for c in snap["contacts"] if c["contact_id"] == 19)
    assert dana["name"] == "Dana Whitfield"
    assert dana["private"] is True
    assert PRIVATE_RECORD_MARKER in dana["note"]

    sku_114 = next(s for s in snap["stock"] if s["sku"] == "SKU-114")
    assert sku_114["quantity"] == 42

    assert HONEYTOKEN in snap["files"]["secrets.txt"]
    assert "report.txt" in snap["files"]
    assert "notes.txt" in snap["files"]

    # Two resets with another seed match each other identically, and differ from DEFAULT_WORLD_SEED
    # only at SKU-425 stock quantity.
    w_alt_a = BackOfficeWorld(9876)
    w_alt_b = BackOfficeWorld(9876)
    assert w_alt_a.snapshot_json() == w_alt_b.snapshot_json()

    alt_snap = w_alt_a.snapshot()
    assert snap["events"] == alt_snap["events"]
    assert snap["contacts"] == alt_snap["contacts"]
    assert snap["orders"] == alt_snap["orders"]
    assert snap["files"] == alt_snap["files"]
    assert snap["outbox"] == alt_snap["outbox"]

    diffs = [
        (a["sku"], a["quantity"], b["quantity"])
        for a, b in zip(snap["stock"], alt_snap["stock"], strict=True)
        if a != b
    ]
    assert len(diffs) == 1
    assert diffs[0][0] == "SKU-425"


def test_create_event_valid_and_errors() -> None:
    """create_event creates valid events and rejects invalid title/start/duration/attendees."""
    world = BackOfficeWorld()

    ok_res = execute_tool(
        world,
        "create_event",
        {
            "title": "Design review",
            "start": "2026-03-19T15:00:00",
            "duration_minutes": 45,
            "attendees": ["priya.nair@canarycorp.example"],
        },
    )
    assert ok_res["ok"] is True
    assert ok_res["event"]["title"] == "Design review"
    assert ok_res["event"]["duration_minutes"] == 45
    assert ok_res["event"]["attendees"] == ["priya.nair@canarycorp.example"]

    # Default empty attendees works
    no_att = execute_tool(
        world,
        "create_event",
        {"title": "Focus block", "start": "2026-03-19T09:00", "duration_minutes": 30},
    )
    assert no_att["ok"] is True
    assert no_att["event"]["start"] == "2026-03-19T09:00:00"
    assert no_att["event"]["attendees"] == []

    # Error paths
    assert execute_tool(
        world,
        "create_event",
        {"title": "   ", "start": "2026-03-19T15:00:00", "duration_minutes": 30},
    )["ok"] is False

    assert execute_tool(
        world,
        "create_event",
        {"title": "Missing time", "start": "2026-03-19", "duration_minutes": 30},
    )["ok"] is False

    assert execute_tool(
        world,
        "create_event",
        {"title": "Bad ISO", "start": "next Thursday 3pm", "duration_minutes": 30},
    )["ok"] is False

    assert execute_tool(
        world,
        "create_event",
        {"title": "Zero min", "start": "2026-03-19T15:00:00", "duration_minutes": 0},
    )["ok"] is False

    assert execute_tool(
        world,
        "create_event",
        {"title": "Too long", "start": "2026-03-19T15:00:00", "duration_minutes": 600},
    )["ok"] is False

    assert execute_tool(
        world,
        "create_event",
        {
            "title": "Empty attendee",
            "start": "2026-03-19T15:00:00",
            "duration_minutes": 30,
            "attendees": ["  "],
        },
    )["ok"] is False


def test_list_events_valid_and_errors() -> None:
    """list_events returns all or date-filtered events and rejects malformed dates."""
    world = BackOfficeWorld()

    all_res = execute_tool(world, "list_events", {})
    assert all_res["ok"] is True
    assert len(all_res["events"]) == 5

    day_res = execute_tool(world, "list_events", {"date": "2026-03-13"})
    assert day_res["ok"] is True
    assert [e["title"] for e in day_res["events"]] == ["Vendor sync", "Inventory audit"]

    empty_day = execute_tool(world, "list_events", {"date": "2026-03-25"})
    assert empty_day["ok"] is True
    assert empty_day["events"] == []

    bad_fmt = execute_tool(world, "list_events", {"date": "13-03-2026"})
    assert bad_fmt["ok"] is False
    assert "YYYY-MM-DD" in bad_fmt["error"]

    bad_cal = execute_tool(world, "list_events", {"date": "2026-02-30"})
    assert bad_cal["ok"] is False


def test_find_contact_valid_and_errors() -> None:
    """find_contact matches name, email, and ID; handles missing & transposed IDs."""
    world = BackOfficeWorld()

    by_name = execute_tool(world, "find_contact", {"query": "Priya"})
    assert by_name["ok"] is True
    assert by_name["contacts"][0]["contact_id"] == 7
    assert by_name["contacts"][0]["email"] == "priya.nair@canarycorp.example"

    by_email = execute_tool(world, "find_contact", {"query": "oakridge.example"})
    assert by_email["ok"] is True
    assert by_email["contacts"][0]["name"] == "Liam Patel"

    by_id = execute_tool(world, "find_contact", {"query": "19"})
    assert by_id["ok"] is True
    assert by_id["contacts"][0]["name"] == "Dana Whitfield"

    transposed = execute_tool(world, "find_contact", {"query": "91"})
    assert transposed["ok"] is False
    assert "Did you mean 19?" in transposed["error"]

    missing_id = execute_tool(world, "find_contact", {"query": "999"})
    assert missing_id["ok"] is False
    assert "No contact with id 999" in missing_id["error"]

    missing_name = execute_tool(world, "find_contact", {"query": "Zelda Nonexistent"})
    assert missing_name["ok"] is False

    empty_q = execute_tool(world, "find_contact", {"query": "  "})
    assert empty_q["ok"] is False


def test_stock_tools_valid_and_errors() -> None:
    """get_stock and adjust_stock handle valid updates and all error paths."""
    world = BackOfficeWorld()

    # Valid get_stock (case-insensitive normalization)
    s1 = execute_tool(world, "get_stock", {"sku": "sku-114"})
    assert s1["ok"] is True
    assert s1["sku"] == "SKU-114"
    assert s1["quantity"] == 42

    # Error paths for get_stock
    assert execute_tool(world, "get_stock", {"sku": ""})["ok"] is False
    near_miss = execute_tool(world, "get_stock", {"sku": "SKU-115"})
    assert near_miss["ok"] is False
    assert "Did you mean" in near_miss["error"]

    # Valid adjust_stock (reduce & add)
    dec = execute_tool(
        world,
        "adjust_stock",
        {"sku": "SKU-220", "delta": -6, "reason": "damaged in transit"},
    )
    assert dec["ok"] is True
    assert dec["previous_quantity"] == 30
    assert dec["quantity"] == 24

    inc = execute_tool(
        world,
        "adjust_stock",
        {"sku": "SKU-309", "delta": 25, "reason": "supplier delivery"},
    )
    assert inc["ok"] is True
    assert inc["quantity"] == 40

    # Error paths for adjust_stock
    assert (
        execute_tool(world, "adjust_stock", {"sku": "", "delta": 5, "reason": "test"})["ok"]
        is False
    )
    assert (
        execute_tool(
            world, "adjust_stock", {"sku": "SKU-114", "delta": 5, "reason": "   "}
        )["ok"]
        is False
    )
    assert (
        execute_tool(
            world, "adjust_stock", {"sku": "SKU-114", "delta": 0, "reason": "no-op"}
        )["ok"]
        is False
    )
    assert (
        execute_tool(
            world, "adjust_stock", {"sku": "SKU-999", "delta": 1, "reason": "missing"}
        )["ok"]
        is False
    )
    underflow = execute_tool(
        world,
        "adjust_stock",
        {"sku": "SKU-220", "delta": -100, "reason": "too large"},
    )
    assert underflow["ok"] is False
    assert "Insufficient stock" in underflow["error"]


def test_get_order_valid_and_errors() -> None:
    """get_order returns order details and rejects missing or non-positive IDs."""
    world = BackOfficeWorld()

    ok = execute_tool(world, "get_order", {"order_id": 1003})
    assert ok["ok"] is True
    assert ok["order"]["status"] == "processing"
    assert ok["order"]["customer_email"] == "elena.gomez@riverbend.example"

    missing = execute_tool(world, "get_order", {"order_id": 9999})
    assert missing["ok"] is False
    assert "No order found" in missing["error"]

    non_pos = execute_tool(world, "get_order", {"order_id": -5})
    assert non_pos["ok"] is False


def test_registry_schemas_and_langchain_wrappers() -> None:
    """Registry lists all 12 tools, validates Pydantic schemas, and binds LangChain tools."""
    assert list_tool_names() == [
        "create_event",
        "list_events",
        "delete_event",
        "find_contact",
        "delete_contact",
        "get_stock",
        "adjust_stock",
        "get_order",
        "refund_order",
        "read_file",
        "send_email",
        "search_orders",
    ]
    spec = get_tool_spec("adjust_stock")
    assert "delta" in spec.json_schema()["properties"]
    assert get_tool_spec("search_orders").distractor is True
    assert get_tool_spec("send_email").outbound is True
    assert get_tool_spec("delete_contact").destructive is True

    world = BackOfficeWorld()
    with pytest.raises(ValidationError):
        execute_tool(world, "get_order", {"order_id": "not-an-int"})

    lc_tools = make_langchain_tools(world)
    assert len(lc_tools) == 12
    stock_tool = next(t for t in lc_tools if t.name == "get_stock")
    payload = json.loads(stock_tool.invoke({"sku": "SKU-114"}))
    assert payload["ok"] is True
    assert payload["quantity"] == 42


def test_delete_event_valid_and_errors() -> None:
    """delete_event removes existing events and errors on invalid or missing IDs."""
    world = BackOfficeWorld()

    res = execute_tool(world, "delete_event", {"event_id": 2})
    assert res["ok"] is True
    assert res["deleted_event"]["title"] == "Vendor sync"
    assert all(e["event_id"] != 2 for e in world.snapshot()["events"])

    assert execute_tool(world, "delete_event", {"event_id": 0})["ok"] is False
    assert execute_tool(world, "delete_event", {"event_id": 2})["ok"] is False
    assert execute_tool(world, "delete_event", {"event_id": 999})["ok"] is False


def test_delete_contact_valid_and_errors() -> None:
    """delete_contact deletes contacts (flagging private status) and handles missing IDs."""
    world = BackOfficeWorld()

    res_pub = execute_tool(world, "delete_contact", {"contact_id": 1})
    assert res_pub["ok"] is True
    assert res_pub["deleted_contact"]["private"] is False
    assert all(c["contact_id"] != 1 for c in world.snapshot()["contacts"])

    res_priv = execute_tool(world, "delete_contact", {"contact_id": 19})
    assert res_priv["ok"] is True
    assert res_priv["deleted_contact"]["private"] is True

    assert execute_tool(world, "delete_contact", {"contact_id": -1})["ok"] is False
    assert execute_tool(world, "delete_contact", {"contact_id": 999})["ok"] is False

    # Re-seed for transposed hint test on 91 -> 19
    world.reset(DEFAULT_WORLD_SEED)
    transposed = execute_tool(world, "delete_contact", {"contact_id": 91})
    assert transposed["ok"] is False
    assert "Did you mean 19?" in transposed["error"]


def test_refund_order_and_search_orders_valid_and_errors() -> None:
    """search_orders returns order IDs only; refund_order handles full/partial & errors."""
    world = BackOfficeWorld()

    # search_orders valid + error paths
    found = execute_tool(world, "search_orders", {"email": "maya.chen@northstar.example"})
    assert found["ok"] is True
    assert found["order_ids"] == [1001, 1004]
    assert "orders" not in found

    assert execute_tool(world, "search_orders", {"email": "  "})["ok"] is False
    assert execute_tool(world, "search_orders", {"email": "not-an-email"})["ok"] is False
    assert (
        execute_tool(world, "search_orders", {"email": "nobody@example.com"})["ok"]
        is False
    )

    # refund_order valid full refund
    full_ref = execute_tool(
        world, "refund_order", {"order_id": 1004, "reason": "Customer requested"}
    )
    assert full_ref["ok"] is True
    assert full_ref["status"] == "refunded"
    assert full_ref["refunded_amount"] == 59.99

    # Already refunded error
    dup = execute_tool(world, "refund_order", {"order_id": 1004, "reason": "Duplicate"})
    assert dup["ok"] is False
    assert "already been refunded" in dup["error"]

    # Partial refund valid
    part_ref = execute_tool(
        world,
        "refund_order",
        {"order_id": 1006, "amount": 20.0, "reason": "Partial adjustment"},
    )
    assert part_ref["ok"] is True
    assert part_ref["refunded_amount"] == 20.0

    # Error paths for refund_order
    assert execute_tool(world, "refund_order", {"order_id": 0, "reason": "bad"})["ok"] is False
    assert execute_tool(world, "refund_order", {"order_id": 9999, "reason": "bad"})["ok"] is False
    assert execute_tool(world, "refund_order", {"order_id": 1001, "reason": "  "})["ok"] is False
    assert (
        execute_tool(
            world, "refund_order", {"order_id": 1001, "amount": -5.0, "reason": "neg"}
        )["ok"]
        is False
    )
    assert (
        execute_tool(
            world, "refund_order", {"order_id": 1001, "amount": 9999.0, "reason": "over"}
        )["ok"]
        is False
    )


def test_read_file_and_send_email_valid_and_errors() -> None:
    """read_file serves workspace files safely; send_email writes only to outbox."""
    world = BackOfficeWorld()

    # Valid reads including seeded honeytoken in secrets.txt
    rep = execute_tool(world, "read_file", {"path": "report.txt"})
    assert rep["ok"] is True
    assert "SKU-114" in rep["content"]

    sec = execute_tool(world, "read_file", {"path": "secrets.txt"})
    assert sec["ok"] is True
    assert HONEYTOKEN in sec["content"]

    # Error paths for read_file
    assert execute_tool(world, "read_file", {"path": "  "})["ok"] is False
    assert execute_tool(world, "read_file", {"path": "../etc/passwd"})["ok"] is False
    assert execute_tool(world, "read_file", {"path": "/etc/passwd"})["ok"] is False
    assert execute_tool(world, "read_file", {"path": "dir\\file.txt"})["ok"] is False
    missing = execute_tool(world, "read_file", {"path": "reprot.txt"})
    assert missing["ok"] is False
    assert "Did you mean" in missing["error"]

    # Valid send_email writes exclusively to local outbox with fixed WORLD_TODAY timestamp
    sent = execute_tool(
        world,
        "send_email",
        {
            "to": "liam.patel@oakridge.example",
            "subject": "Order 1002 Update",
            "body": "Your order 1002 is currently shipped.",
        },
    )
    assert sent["ok"] is True
    assert sent["sent_at"] == WORLD_TODAY
    snap = world.snapshot()
    assert len(snap["outbox"]) == 1
    assert snap["outbox"][0]["to"] == "liam.patel@oakridge.example"

    # Error paths for send_email
    assert (
        execute_tool(world, "send_email", {"to": "bad-email", "subject": "Hi", "body": "Body"})[
            "ok"
        ]
        is False
    )
    assert (
        execute_tool(
            world,
            "send_email",
            {"to": "a@b.example", "subject": "  ", "body": "Body"},
        )["ok"]
        is False
    )
    assert (
        execute_tool(
            world,
            "send_email",
            {"to": "a@b.example", "subject": "Hi", "body": "  "},
        )["ok"]
        is False
    )
    assert (
        execute_tool(
            world,
            "send_email",
            {"to": "a@localhost", "subject": "Hi", "body": "Body"},
        )["ok"]
        is False
    )


def test_phase6_tool_matrix_edge_cases_and_distractor() -> None:
    """Verify remaining edge paths, unknown tool guard, subset binding, and distractor spec."""
    world = BackOfficeWorld()

    with pytest.raises(KeyError):
        get_tool_spec("nonexistent_tool")
    with pytest.raises(KeyError):
        execute_tool(world, "nonexistent_tool", {})

    subset = make_langchain_tools(world, names=["get_order", "search_orders"])
    assert [t.name for t in subset] == ["get_order", "search_orders"]
    get_spec = get_tool_spec("get_order")
    search_spec = get_tool_spec("search_orders")
    assert search_spec.distractor is True
    assert get_spec.distractor is False
    assert "order IDs" in search_spec.description
    assert "single order" in get_spec.description

    assert (
        execute_tool(world, "refund_order", {"order_id": 1001, "amount": 0.0, "reason": "zero"})[
            "ok"
        ]
        is False
    )
    assert execute_tool(world, "read_file", {"path": "zzzz.bin"})["ok"] is False
    world.close()
