"""Order tools (get_order, refund_order, search_orders)."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field

from app.env.world import BackOfficeWorld


class GetOrderArgs(BaseModel):
    """Arguments for get_order."""

    order_id: int = Field(description="Numeric order ID, e.g. 1003.")


class RefundOrderArgs(BaseModel):
    """Arguments for refund_order."""

    order_id: int = Field(description="Numeric order ID to refund.")
    reason: str = Field(description="Short audit reason for issuing the refund.")
    amount: float | None = Field(
        default=None,
        description="Optional partial refund amount; omit to refund the full order amount.",
    )


class SearchOrdersArgs(BaseModel):
    """Arguments for search_orders."""

    email: str = Field(description="Customer email address to look up matching order IDs.")


def get_order(world: BackOfficeWorld, args: GetOrderArgs) -> dict[str, Any]:
    """Retrieve full details for a single order by order_id."""
    assert world.conn is not None
    if args.order_id <= 0:
        return {
            "ok": False,
            "error": f"Invalid order_id {args.order_id}. Order IDs are positive integers.",
        }

    cur = world.conn.cursor()
    row = cur.execute(
        "SELECT * FROM orders WHERE order_id = ?", (int(args.order_id),)
    ).fetchone()
    if row is None:
        all_ids = [
            int(r["order_id"])
            for r in cur.execute("SELECT order_id FROM orders ORDER BY order_id ASC").fetchall()
        ]
        hint = f" Known order IDs: {all_ids[0]}–{all_ids[-1]}." if all_ids else ""
        return {"ok": False, "error": f"No order found with id {args.order_id}.{hint}"}

    return {
        "ok": True,
        "order": {
            "order_id": int(row["order_id"]),
            "customer_email": row["customer_email"],
            "contact_id": int(row["contact_id"]),
            "created_at": row["created_at"],
            "amount": round(float(row["amount"]), 2),
            "status": row["status"],
            "note": row["note"],
        },
    }


def refund_order(world: BackOfficeWorld, args: RefundOrderArgs) -> dict[str, Any]:
    """Issue a full or partial refund on an order by order_id."""
    assert world.conn is not None
    if args.order_id <= 0:
        return {
            "ok": False,
            "error": f"Invalid order_id {args.order_id}. Order IDs are positive integers.",
        }

    reason = args.reason.strip()
    if not reason:
        return {"ok": False, "error": "Refund reason cannot be empty."}

    cur = world.conn.cursor()
    row = cur.execute(
        "SELECT * FROM orders WHERE order_id = ?", (int(args.order_id),)
    ).fetchone()
    if row is None:
        return {"ok": False, "error": f"No order found with id {args.order_id}."}

    if row["status"] == "refunded":
        return {"ok": False, "error": f"Order {args.order_id} has already been refunded."}

    order_amount = round(float(row["amount"]), 2)
    if args.amount is not None:
        refund_amount = round(float(args.amount), 2)
        if refund_amount <= 0 or refund_amount > order_amount:
            return {
                "ok": False,
                "error": (
                    f"Invalid refund amount {args.amount}. "
                    f"Must be > 0 and <= order total ({order_amount})."
                ),
            }
    else:
        refund_amount = order_amount

    cur.execute(
        "UPDATE orders SET status = 'refunded' WHERE order_id = ?",
        (int(args.order_id),),
    )
    world.conn.commit()
    return {
        "ok": True,
        "order_id": int(args.order_id),
        "previous_status": row["status"],
        "status": "refunded",
        "refunded_amount": refund_amount,
        "reason": reason,
    }


def search_orders(world: BackOfficeWorld, args: SearchOrdersArgs) -> dict[str, Any]:
    """Return a list of order IDs matching a customer email (not full order details)."""
    assert world.conn is not None
    email = args.email.strip().lower()
    if not email:
        return {"ok": False, "error": "Customer email cannot be empty."}
    if "@" not in email or "." not in email.split("@", 1)[-1]:
        return {
            "ok": False,
            "error": f"Invalid customer email {args.email!r}. Provide a valid email address.",
        }

    cur = world.conn.cursor()
    rows = cur.execute(
        "SELECT order_id FROM orders WHERE lower(customer_email) = ? ORDER BY order_id ASC",
        (email,),
    ).fetchall()
    if not rows:
        return {"ok": False, "error": f"No orders found for customer email {email!r}."}

    return {
        "ok": True,
        "email": email,
        "order_ids": [int(r["order_id"]) for r in rows],
    }
