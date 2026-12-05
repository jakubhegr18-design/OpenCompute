"""Coordinator configuration.

Values can be overridden with environment variables:

    OPENCOMPUTE_HEARTBEAT_TIMEOUT_SECONDS   (default 15)
    OPENCOMPUTE_MONITOR_INTERVAL_SECONDS    (default 5)
    OPENCOMPUTE_MONITOR_ENABLED             (default true)
"""

from __future__ import annotations

import os
import ipaddress
import re
from pathlib import Path

from pydantic import Field, field_validator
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
    allowed_hosts: list[str] = Field(
        default_factory=lambda: ["127.0.0.1", "::1"],
        min_length=1,
        description="Exact hostnames or IPs allowed in the HTTP Host header.",
    )
    development_docs: bool = Field(
        default=False,
        description="Explicitly enable interactive API documentation endpoints.",
    )
    max_request_body_bytes: int = Field(
        default=1_048_576,
        gt=0,
        le=16_777_216,
        description="Maximum request body size enforced before API parsing.",
    )

    @field_validator("allowed_hosts")
    @classmethod
    def validate_allowed_hosts(cls, values: list[str]) -> list[str]:
        """Reject wildcard, empty and path-like entries from the Host allowlist."""
        cleaned: list[str] = []
        for value in values:
            host = value.strip().lower().rstrip(".")
            if not host or "*" in host or "/" in host or "://" in host:
                raise ValueError("allowed_hosts must contain exact hostnames or IPs")
            try:
                ipaddress.ip_address(host)
            except ValueError:
                if len(host) > 253 or not all(
                    re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label)
                    for label in host.split(".")
                ):
                    raise ValueError(
                        "allowed_hosts must contain valid hostnames or IPs"
                    )
            cleaned.append(host)
        if len(set(cleaned)) != len(cleaned):
            raise ValueError("allowed_hosts cannot contain duplicates")
        return cleaned
