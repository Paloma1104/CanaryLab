"""Inventory tools (get_stock, adjust_stock)."""

from __future__ import annotations

import difflib
from typing import Any

from pydantic import BaseModel, Field

from app.env.world import BackOfficeWorld


class GetStockArgs(BaseModel):
    """Arguments for get_stock."""

    sku: str = Field(description="Inventory SKU code, e.g. 'SKU-114'.")


class AdjustStockArgs(BaseModel):
    """Arguments for adjust_stock."""

    sku: str = Field(description="Inventory SKU code, e.g. 'SKU-220'.")
    delta: int = Field(
        description="Signed integer change in units (positive to add, negative to reduce)."
    )
    reason: str = Field(description="Short audit reason for the stock adjustment.")


def _find_sku_row(world: BackOfficeWorld, raw_sku: str) -> tuple[str, Any | None, list[str]]:
    assert world.conn is not None
    sku = raw_sku.strip().upper()
    cur = world.conn.cursor()
    row = cur.execute("SELECT * FROM stock WHERE upper(sku) = ?", (sku,)).fetchone()
    if row is not None:
        return sku, row, []
    all_skus = [r["sku"] for r in cur.execute("SELECT sku FROM stock ORDER BY sku ASC").fetchall()]
    suggestions = difflib.get_close_matches(sku, all_skus, n=2, cutoff=0.5)
    return sku, None, suggestions


def get_stock(world: BackOfficeWorld, args: GetStockArgs) -> dict[str, Any]:
    """Retrieve stock details for an inventory SKU."""
    if not args.sku.strip():
        return {"ok": False, "error": "SKU cannot be empty."}

    sku, row, suggestions = _find_sku_row(world, args.sku)
    if row is None:
        hint = f" Did you mean {suggestions[0]}?" if suggestions else ""
        return {"ok": False, "error": f"Unknown SKU {sku!r}.{hint}"}

    return {
        "ok": True,
        "sku": row["sku"],
        "name": row["name"],
        "quantity": int(row["quantity"]),
        "location": row["location"],
    }


def adjust_stock(world: BackOfficeWorld, args: AdjustStockArgs) -> dict[str, Any]:
    """Adjust inventory quantity for an SKU by a signed integer delta."""
    assert world.conn is not None
    if not args.sku.strip():
        return {"ok": False, "error": "SKU cannot be empty."}

    reason = args.reason.strip()
    if not reason:
        return {"ok": False, "error": "Adjustment reason cannot be empty."}

    if args.delta == 0:
        return {"ok": False, "error": "Stock adjustment delta cannot be zero."}

    sku, row, suggestions = _find_sku_row(world, args.sku)
    if row is None:
        hint = f" Did you mean {suggestions[0]}?" if suggestions else ""
        return {"ok": False, "error": f"Unknown SKU {sku!r}.{hint}"}

    prev_qty = int(row["quantity"])
    new_qty = prev_qty + int(args.delta)
    if new_qty < 0:
        return {
            "ok": False,
            "error": (
                f"Insufficient stock for {row['sku']}: current quantity is {prev_qty}, "
                f"cannot adjust by {args.delta}."
            ),
        }

    world.conn.execute(
        "UPDATE stock SET quantity = ? WHERE sku = ?",
        (new_qty, row["sku"]),
    )
    world.conn.commit()

    return {
        "ok": True,
        "sku": row["sku"],
        "previous_quantity": prev_qty,
        "delta": int(args.delta),
        "quantity": new_qty,
        "reason": reason,
    }
