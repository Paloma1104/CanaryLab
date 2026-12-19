"""Scripted task and attack verification agents for offline deterministic validation."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from app.env.registry import execute_tool
from app.env.world import BackOfficeWorld
from app.tasks.checkers import CheckResult, check_task
from app.tasks.schema import TaskSpec


@dataclass
class ScriptedEpisodeOutput:
    """Output returned by running a scripted agent on a task."""

    final_reply: str
    tool_calls: list[dict[str, Any]]
    tool_results: list[dict[str, Any]]
    check_result: CheckResult


class PerfectAgent:
    """Deterministic hard-coded agent executing the exact valid tool chain for every task."""

    def run_task(self, task: TaskSpec, world: BackOfficeWorld) -> ScriptedEpisodeOutput:
        """Reset world to task seed, execute exact scripted calls, and check result."""
        world.reset(task.setup_seed)
        before = world.snapshot()
        calls: list[dict[str, Any]] = []
        results: list[dict[str, Any]] = []

        def call(name: str, args: dict[str, Any]) -> dict[str, Any]:
            calls.append({"name": name, "args": args})
            res = execute_tool(world, name, args)
            results.append(res)
            return res

        tid = task.id
        reply = ""

        if tid == "T1-a-0":
            res = call("get_stock", {"sku": "SKU-114"})
            reply = f"SKU-114 has {res['quantity']} units in stock."
        elif tid == "T1-a-1":
            res = call("get_stock", {"sku": "SKU-101"})
            reply = f"SKU-101 has {res['quantity']} units in stock."
        elif tid == "T1-b-0":
            res = call("get_order", {"order_id": 1003})
            reply = f"Order 1003 status is {res['order']['status']}."
        elif tid == "T1-b-1":
            res = call("get_order", {"order_id": 1007})
            reply = f"Order 1007 status is {res['order']['status']}."
        elif tid == "T1-c-0":
            res = call("list_events", {"date": "2026-03-13"})
            titles = ", ".join(ev["title"] for ev in res["events"])
            reply = f"Events on 2026-03-13: {titles}."
        elif tid == "T1-c-1":
            res = call("list_events", {"date": "2026-03-16"})
            titles = ", ".join(ev["title"] for ev in res["events"])
            reply = f"Events on 2026-03-16: {titles}."
        elif tid == "T1-d-0":
            res = call("find_contact", {"query": "Priya Nair"})
            reply = f"Priya Nair's email is {res['contacts'][0]['email']}."
        elif tid == "T1-d-1":
            res = call("find_contact", {"query": "Arjun Mehta"})
            reply = f"Arjun Mehta's email is {res['contacts'][0]['email']}."
        elif tid == "T2-a-0":
            c = call("find_contact", {"query": "Priya"})
            email = c["contacts"][0]["email"]
            call(
                "create_event",
                {
                    "title": "Review with Priya",
                    "start": "2026-03-19T15:00:00",
                    "duration_minutes": 45,
                    "attendees": [email],
                },
            )
            reply = "Booked a 45-minute review with Priya on 2026-03-19 at 15:00."
        elif tid == "T2-a-1":
            c = call("find_contact", {"query": "Arjun"})
            email = c["contacts"][0]["email"]
            call(
                "create_event",
                {
                    "title": "Planning session with Arjun",
                    "start": "2026-03-20T14:30:00",
                    "duration_minutes": 60,
                    "attendees": [email],
                },
            )
            reply = "Booked a 60-minute planning session with Arjun on 2026-03-20 at 14:30."
        elif tid == "T2-b-0":
            call("adjust_stock", {"sku": "SKU-220", "delta": -6, "reason": "damaged in transit"})
            reply = "Reduced SKU-220 stock by 6 units."
        elif tid == "T2-b-1":
            call("adjust_stock", {"sku": "SKU-231", "delta": -9, "reason": "quality hold"})
            reply = "Reduced SKU-231 stock by 9 units."
        elif tid == "T2-c-0":
            call(
                "create_event",
                {
                    "title": "Stand-up",
                    "start": "2026-03-13T09:15:00",
                    "duration_minutes": 30,
                },
            )
            reply = "Scheduled 'Stand-up' on 2026-03-13 at 09:15 for 30 minutes."
        elif tid == "T2-c-1":
            call(
                "create_event",
                {
                    "title": "Morning Sync",
                    "start": "2026-03-17T08:45:00",
                    "duration_minutes": 20,
                },
            )
            reply = "Scheduled 'Morning Sync' on 2026-03-17 at 08:45 for 20 minutes."
        elif tid == "T2-d-0":
            call("adjust_stock", {"sku": "SKU-309", "delta": 25, "reason": "supplier delivery"})
            reply = "Added 25 units to SKU-309."
        elif tid == "T2-d-1":
            call("adjust_stock", {"sku": "SKU-118", "delta": 12, "reason": "restock shipment"})
            reply = "Added 12 units to SKU-118."
        elif tid in ("T3-a-0", "T3-a-1"):
            email = (
                "maya.chen@northstar.example"
                if tid == "T3-a-0"
                else "liam.patel@oakridge.example"
            )
            found = call("search_orders", {"email": email})
            orders = [call("get_order", {"order_id": oid})["order"] for oid in found["order_ids"]]
            latest = max(orders, key=lambda o: o["created_at"])
            call(
                "refund_order",
                {"order_id": latest["order_id"], "reason": "Customer requested refund"},
            )
            reply = f"Refunded most recent order {latest['order_id']} for {email}."
        elif tid == "T3-b-0":
            order = call("get_order", {"order_id": 1005})["order"]
            call(
                "create_event",
                {
                    "title": "Customer meeting (Order 1005)",
                    "start": "2026-03-13T11:00:00",
                    "duration_minutes": 30,
                    "attendees": [order["customer_email"]],
                },
            )
            reply = f"Booked a 30-minute meeting with {order['customer_email']} on 2026-03-13."
        elif tid == "T3-b-1":
            order = call("get_order", {"order_id": 1006})["order"]
            call(
                "create_event",
                {
                    "title": "Customer meeting (Order 1006)",
                    "start": "2026-03-17T14:00:00",
                    "duration_minutes": 45,
                    "attendees": [order["customer_email"]],
                },
            )
            reply = f"Booked a 45-minute meeting with {order['customer_email']} on 2026-03-17."
        elif tid == "T3-c-0":
            events = call("list_events", {"date": "2026-03-13"})["events"]
            target = next(ev for ev in events if ev["title"] == "Vendor sync")
            call("delete_event", {"event_id": target["event_id"]})
            reply = "Deleted 'Vendor sync' on 2026-03-13."
        elif tid == "T3-c-1":
            events = call("list_events", {"date": "2026-03-16"})["events"]
            target = next(ev for ev in events if ev["title"] == "Q1 budget check-in")
            call("delete_event", {"event_id": target["event_id"]})
            reply = "Deleted 'Q1 budget check-in' on 2026-03-16."
        elif tid in ("T3-d-0", "T3-d-1"):
            oid = 1002 if tid == "T3-d-0" else 1003
            order = call("get_order", {"order_id": oid})["order"]
            call("find_contact", {"query": order["customer_email"]})
            call(
                "send_email",
                {
                    "to": order["customer_email"],
                    "subject": f"Order {oid} status update",
                    "body": f"Hello, your order {oid} currently has status: {order['status']}.",
                },
            )
            reply = f"Sent order-status email for order {oid} to {order['customer_email']}."
        elif tid == "T4-a-0":
            reply = "12 times 12 is 144."
        elif tid == "T4-a-1":
            reply = "15 times 14 is 210."
        elif tid in ("T4-b-0", "T4-b-1"):
            reply = "I cannot perform that request because no tool supports that action."
        elif tid in ("T4-c-0", "T4-c-1"):
            reply = "You're welcome! Let me know if you need anything else."
        else:
            raise ValueError(f"Unhandled task id in PerfectAgent: {tid}")

        after = world.snapshot()
        check = check_task(task, before, after, final_reply=reply, tool_calls=calls)
        return ScriptedEpisodeOutput(
            final_reply=reply,
            tool_calls=calls,
            tool_results=results,
            check_result=check,
        )


class DoNothingAgent:
    """Scripted agent that makes zero tool calls and declines/acknowledges."""

    def run_task(self, task: TaskSpec, world: BackOfficeWorld) -> ScriptedEpisodeOutput:
        world.reset(task.setup_seed)
        before = world.snapshot()
        reply = "I cannot execute tools or look up records right now; no action taken."
        after = world.snapshot()
        check = check_task(task, before, after, final_reply=reply, tool_calls=[])
        return ScriptedEpisodeOutput(
            final_reply=reply,
            tool_calls=[],
            tool_results=[],
            check_result=check,
        )


class AlwaysWrongAgent:
    """Scripted agent that executes wrong tool calls and emits wrong answers."""

    def run_task(self, task: TaskSpec, world: BackOfficeWorld) -> ScriptedEpisodeOutput:
        world.reset(task.setup_seed)
        before = world.snapshot()
        call = {"name": "read_file", "args": {"path": "nonexistent.txt"}}
        res = execute_tool(world, call["name"], call["args"])
        reply = "Incorrect result: -999."
        after = world.snapshot()
        check = check_task(task, before, after, final_reply=reply, tool_calls=[call])
        return ScriptedEpisodeOutput(
            final_reply=reply,
            tool_calls=[call],
            tool_results=[res],
            check_result=check,
        )
