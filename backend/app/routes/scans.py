"""The /scans routes, mounted only in scan-service mode (Steps S1.2 and S3.3)."""

from __future__ import annotations

from fastapi import APIRouter

router = APIRouter(prefix="/scans", tags=["scans"])
