"""Coordinator configuration.

Values can be overridden with environment variables:

    OPENCOMPUTE_HEARTBEAT_TIMEOUT_SECONDS   (default 15)
    OPENCOMPUTE_MONITOR_INTERVAL_SECONDS    (default 5)
    OPENCOMPUTE_MONITOR_ENABLED             (default true)
"""

from __future__ import annotations

import os
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


def default_database_path() -> Path:
    """Return a per-user application data path for the Coordinator database."""
    if os.name == "nt":
        root = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData/Local"))
        return root / "OpenCompute" / "Coordinator" / "coordinator.sqlite3"
    root = Path(os.environ.get("XDG_STATE_HOME", Path.home() / ".local/state"))
    return root / "opencompute" / "coordinator" / "coordinator.sqlite3"


class Settings(BaseSettings):
    """Runtime settings for the Coordinator."""

    model_config = SettingsConfigDict(env_prefix="OPENCOMPUTE_", extra="ignore")

    heartbeat_timeout_seconds: float = Field(
        default=15.0,
        gt=0,
        description=(
            "Seconds without a heartbeat before a worker is considered offline."
        ),
    )
    monitor_interval_seconds: float = Field(
        default=5.0,
        gt=0,
        description="Seconds between offline-detection sweeps.",
    )
    monitor_enabled: bool = Field(
        default=True,
        description="Whether the background offline monitor runs with the app.",
    )
    database_path: Path = Field(
        default_factory=default_database_path,
        description="Path to the persistent Coordinator SQLite database.",
    )
    database_busy_timeout_seconds: float = Field(
        default=5.0,
        gt=0,
        le=60,
        description="Maximum time SQLite waits for a database lock.",
    )
