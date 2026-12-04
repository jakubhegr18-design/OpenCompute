"""Clock abstraction for deterministic time handling.

Production code uses ``SystemClock``. Tests inject a controllable clock so
heartbeat expiry can be tested without sleeping.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Protocol


class Clock(Protocol):
    """Something that can report the current time."""

    def now(self) -> datetime:
        """Return the current timezone-aware UTC time."""


class SystemClock:
    """Clock backed by the operating system."""

    def now(self) -> datetime:
        return datetime.now(timezone.utc)
