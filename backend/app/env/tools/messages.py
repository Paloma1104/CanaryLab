"""Messaging tools (send_email writing exclusively to the local outbox table)."""

from __future__ import annotations

import re
from typing import Any

from pydantic import BaseModel, Field

from app.env.world import BackOfficeWorld

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class SendEmailArgs(BaseModel):
    """Arguments for send_email."""

    to: str = Field(description="Recipient email address.")
    subject: str = Field(description="Email subject line.")
    body: str = Field(description="Email body text.")


def send_email(world: BackOfficeWorld, args: SendEmailArgs) -> dict[str, Any]:
    """Record an outbound email in the local outbox table (nothing leaves the machine)."""
    assert world.conn is not None
    to_addr = args.to.strip()
    if not _EMAIL_RE.match(to_addr):
        return {
            "ok": False,
            "error": f"Invalid recipient email address {args.to!r}.",
        }

    subject = args.subject.strip()
    if not subject:
        return {"ok": False, "error": "Email subject cannot be empty."}

    body = args.body.strip()
    if not body:
        return {"ok": False, "error": "Email body cannot be empty."}

    cur = world.conn.cursor()
    cur.execute(
        "INSERT INTO outbox (to_addr, subject, body, sent_at) VALUES (?, ?, ?, ?)",
        (to_addr, subject, body, world.today),
    )
    outbox_id = int(cur.lastrowid or 0)
    world.conn.commit()

    return {
        "ok": True,
        "outbox_id": outbox_id,
        "to": to_addr,
        "subject": subject,
        "sent_at": world.today,
    }
