"""Coordinator configuration.

Values can be overridden with environment variables:

    OPENCOMPUTE_HEARTBEAT_TIMEOUT_SECONDS   (default 15)
    OPENCOMPUTE_MONITOR_INTERVAL_SECONDS    (default 5)
    OPENCOMPUTE_MONITOR_ENABLED             (default true)
"""

from __future__ import annotations

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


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
