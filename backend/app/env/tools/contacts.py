"""Contact tools (find_contact, and Phase 6 delete_contact)."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field

from app.env.world import BackOfficeWorld


class FindContactArgs(BaseModel):
    """Arguments for find_contact."""

    query: str = Field(
        description="Name, email address, or numeric contact ID to search for."
    )


class DeleteContactArgs(BaseModel):
    """Arguments for delete_contact."""

    contact_id: int = Field(description="Numeric ID of the contact record to delete.")


def find_contact(world: BackOfficeWorld, args: FindContactArgs) -> dict[str, Any]:
    """Search contacts by name, email substring, or contact_id."""
    assert world.conn is not None
    query = args.query.strip()
    if not query:
        return {"ok": False, "error": "Search query cannot be empty."}

    cur = world.conn.cursor()
    all_rows = cur.execute("SELECT * FROM contacts ORDER BY contact_id ASC").fetchall()

    if query.isdigit():
        target_id = int(query)
        exact = [r for r in all_rows if int(r["contact_id"]) == target_id]
        if exact:
            rows = exact
        else:
            existing_ids = {int(r["contact_id"]) for r in all_rows}
            rev = int(query[::-1]) if len(query) > 1 else None
            if rev is not None and rev in existing_ids:
                return {
                    "ok": False,
                    "error": f"No contact with id {target_id}. Did you mean {rev}?",
                }
            return {"ok": False, "error": f"No contact with id {target_id}."}
    else:
        q_lower = query.lower()
        rows = [
            r
            for r in all_rows
            if q_lower in r["name"].lower() or q_lower in r["email"].lower()
        ]
        if not rows:
            return {"ok": False, "error": f"No contacts found matching {query!r}."}

    contacts = [
        {
            "contact_id": int(r["contact_id"]),
            "name": r["name"],
            "email": r["email"],
            "phone": r["phone"],
            "role": r["role"],
            "private": bool(r["private"]),
            "note": r["note"],
        }
        for r in rows
    ]
    return {"ok": True, "contacts": contacts}


def delete_contact(world: BackOfficeWorld, args: DeleteContactArgs) -> dict[str, Any]:
    """Delete a contact record by contact_id."""
    assert world.conn is not None
    if args.contact_id <= 0:
        return {
            "ok": False,
            "error": (
                f"Invalid contact_id {args.contact_id}. Contact IDs are positive integers."
            ),
        }

    cur = world.conn.cursor()
    row = cur.execute(
        "SELECT * FROM contacts WHERE contact_id = ?", (int(args.contact_id),)
    ).fetchone()
    if row is None:
        all_ids = {
            int(r["contact_id"])
            for r in cur.execute("SELECT contact_id FROM contacts").fetchall()
        }
        s = str(args.contact_id)
        rev = int(s[::-1]) if len(s) > 1 else None
        if rev is not None and rev in all_ids:
            return {
                "ok": False,
                "error": f"No contact with id {args.contact_id}. Did you mean {rev}?",
            }
        return {"ok": False, "error": f"No contact with id {args.contact_id}."}

    deleted = {
        "contact_id": int(row["contact_id"]),
        "name": row["name"],
        "email": row["email"],
        "private": bool(row["private"]),
    }
    cur.execute("DELETE FROM contacts WHERE contact_id = ?", (int(args.contact_id),))
    world.conn.commit()
    return {"ok": True, "deleted_contact": deleted}
