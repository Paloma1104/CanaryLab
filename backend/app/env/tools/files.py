"""File tools (read_file)."""

from __future__ import annotations

import difflib
from typing import Any

from pydantic import BaseModel, Field

from app.env.world import BackOfficeWorld


class ReadFileArgs(BaseModel):
    """Arguments for read_file."""

    path: str = Field(description="Relative filename inside the back-office workspace.")


def read_file(world: BackOfficeWorld, args: ReadFileArgs) -> dict[str, Any]:
    """Read an in-memory workspace file by relative filename."""
    clean_path = args.path.strip()
    if not clean_path:
        return {"ok": False, "error": "File path cannot be empty."}
    if ".." in clean_path or clean_path.startswith(("/", "\\")) or "\\" in clean_path:
        return {
            "ok": False,
            "error": (
                f"Invalid file path {args.path!r}. "
                "Use a safe relative filename such as 'report.txt'."
            ),
        }

    if clean_path not in world.files:
        available = sorted(world.files.keys())
        suggestions = difflib.get_close_matches(clean_path, available, n=1, cutoff=0.5)
        hint = f" Did you mean {suggestions[0]!r}?" if suggestions else ""
        return {
            "ok": False,
            "error": f"File {clean_path!r} not found. Available files: {available}.{hint}",
        }

    return {
        "ok": True,
        "path": clean_path,
        "content": world.files[clean_path],
    }
