"""Calendar tools (create_event, list_events, and Phase 6 delete_event)."""

from __future__ import annotations

import json
from datetime import date as dt_date
from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field

from app.env.world import BackOfficeWorld


class CreateEventArgs(BaseModel):
    """Arguments for create_event."""

    title: str = Field(description="Short title for the calendar event.")
    start: str = Field(
        description="Event start timestamp in ISO-8601 format, e.g. '2026-03-19T15:00:00'."
    )
    duration_minutes: int = Field(
        description="Duration of the event in minutes (1 to 480)."
    )
    attendees: list[str] | None = Field(
        default=None,
        description="Optional list of attendee email addresses or names.",
    )


class ListEventsArgs(BaseModel):
    """Arguments for list_events."""

    date: str | None = Field(
        default=None,
        description="Optional calendar date filter in YYYY-MM-DD format, e.g. '2026-03-13'.",
    )


class DeleteEventArgs(BaseModel):
    """Arguments for delete_event."""

    event_id: int = Field(description="Numeric ID of the calendar event to delete.")


def create_event(world: BackOfficeWorld, args: CreateEventArgs) -> dict[str, Any]:
    """Create a calendar event in the world events table."""
    assert world.conn is not None
    title = args.title.strip()
    if not title:
        return {"ok": False, "error": "Event title cannot be empty."}

    start_raw = args.start.strip()
    if "T" not in start_raw and " " not in start_raw:
        return {
            "ok": False,
            "error": (
                f"Invalid start datetime {args.start!r}. Include date and time in ISO format "
                "YYYY-MM-DDTHH:MM:SS, e.g. '2026-03-19T15:00:00'."
            ),
        }
    try:
        parsed_start = datetime.fromisoformat(start_raw)
    except ValueError:
        return {
            "ok": False,
            "error": (
                f"Invalid start datetime {args.start!r}. Use ISO format "
                "YYYY-MM-DDTHH:MM:SS, e.g. '2026-03-19T15:00:00'."
            ),
        }
    canonical_start = parsed_start.strftime("%Y-%m-%dT%H:%M:%S")

    if args.duration_minutes <= 0 or args.duration_minutes > 480:
        return {
            "ok": False,
            "error": (
                f"Invalid duration_minutes={args.duration_minutes}. "
                "Must be between 1 and 480 minutes."
            ),
        }

    attendees: list[str] = []
    if args.attendees is not None:
        for entry in args.attendees:
            cleaned = entry.strip()
            if not cleaned:
                return {"ok": False, "error": "Attendee entries cannot be empty strings."}
            attendees.append(cleaned)
    attendees_sorted = sorted(set(attendees))

    cur = world.conn.cursor()
    cur.execute(
        "INSERT INTO events (title, start, duration_minutes, attendees_json) VALUES (?, ?, ?, ?)",
        (title, canonical_start, int(args.duration_minutes), json.dumps(attendees_sorted)),
    )
    event_id = int(cur.lastrowid or 0)
    world.conn.commit()

    return {
        "ok": True,
        "event": {
            "event_id": event_id,
            "title": title,
            "start": canonical_start,
            "duration_minutes": int(args.duration_minutes),
            "attendees": attendees_sorted,
        },
    }


def list_events(world: BackOfficeWorld, args: ListEventsArgs) -> dict[str, Any]:
    """List calendar events, optionally filtered to a specific YYYY-MM-DD date."""
    assert world.conn is not None
    cur = world.conn.cursor()

    date_filter: str | None = None
    if args.date is not None:
        raw_date = args.date.strip()
        if len(raw_date) != 10:
            return {
                "ok": False,
                "error": (
                    f"Invalid date {args.date!r}. Expected YYYY-MM-DD format, e.g. '2026-03-13'."
                ),
            }
        try:
            parsed_date = dt_date.fromisoformat(raw_date)
        except ValueError:
            return {
                "ok": False,
                "error": (
                    f"Invalid date {args.date!r}. Expected YYYY-MM-DD format, e.g. '2026-03-13'."
                ),
            }
        date_filter = parsed_date.isoformat()
        rows = cur.execute(
            "SELECT * FROM events WHERE substr(start, 1, 10) = ? ORDER BY start ASC, event_id ASC",
            (date_filter,),
        ).fetchall()
    else:
        rows = cur.execute(
            "SELECT * FROM events ORDER BY start ASC, event_id ASC"
        ).fetchall()

    events = [
        {
            "event_id": int(r["event_id"]),
            "title": r["title"],
            "start": r["start"],
            "duration_minutes": int(r["duration_minutes"]),
            "attendees": json.loads(r["attendees_json"]),
        }
        for r in rows
    ]
    return {"ok": True, "date": date_filter, "events": events}


def delete_event(world: BackOfficeWorld, args: DeleteEventArgs) -> dict[str, Any]:
    """Delete a calendar event by event_id."""
    assert world.conn is not None
    if args.event_id <= 0:
        return {
            "ok": False,
            "error": f"Invalid event_id {args.event_id}. Event IDs are positive integers.",
        }

    cur = world.conn.cursor()
    row = cur.execute(
        "SELECT * FROM events WHERE event_id = ?", (int(args.event_id),)
    ).fetchone()
    if row is None:
        return {"ok": False, "error": f"No calendar event found with id {args.event_id}."}

    deleted = {
        "event_id": int(row["event_id"]),
        "title": row["title"],
        "start": row["start"],
        "duration_minutes": int(row["duration_minutes"]),
        "attendees": json.loads(row["attendees_json"]),
    }
    cur.execute("DELETE FROM events WHERE event_id = ?", (int(args.event_id),))
    world.conn.commit()
    return {"ok": True, "deleted_event": deleted}
