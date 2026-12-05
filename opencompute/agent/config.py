"""Worker Agent configuration.

Values can be overridden with environment variables prefixed with
``OPENCOMPUTE_AGENT_``:

    OPENCOMPUTE_AGENT_COORDINATOR_URL      (default http://127.0.0.1:8000)
    OPENCOMPUTE_AGENT_WORKER_ID            (default generated per machine)
    OPENCOMPUTE_AGENT_DISPLAY_NAME         (default OpenCompute worker)
    OPENCOMPUTE_AGENT_SIMULATED            (default false)
    OPENCOMPUTE_AGENT_TAGS                 (JSON array, default [])
    OPENCOMPUTE_AGENT_HEARTBEAT_INTERVAL_SECONDS (default 5)
    OPENCOMPUTE_AGENT_RETRY_INTERVAL_SECONDS     (default 5)
    OPENCOMPUTE_AGENT_REQUEST_TIMEOUT_SECONDS    (default 5)
    OPENCOMPUTE_AGENT_MONITOR_ENABLED            (default true)
    OPENCOMPUTE_AGENT_MAX_CPU_PERCENT            (default 90)
    OPENCOMPUTE_AGENT_MAX_MEMORY_PERCENT         (default 90)
    OPENCOMPUTE_AGENT_MAX_GPU_PERCENT            (default 90)
    OPENCOMPUTE_AGENT_MAX_VRAM_PERCENT           (default 90)
"""

from __future__ import annotations

from pathlib import Path
from urllib.parse import urlsplit

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from ..coordinator.models import WORKER_ID_PATTERN, Tag
from .machine_id import generate_worker_id


def validate_coordinator_url(value: str) -> str:
    """Require verified HTTPS or HTTP on one of the two literal loopback IPs."""
    cleaned = value.strip()
    try:
        parsed = urlsplit(cleaned)
        hostname = parsed.hostname
        _ = parsed.port
    except ValueError as exc:
        raise ValueError("coordinator_url is malformed") from exc
    if (
        parsed.scheme not in {"http", "https"}
        or hostname is None
        or parsed.username is not None
        or parsed.password is not None
        or parsed.query
        or parsed.fragment
        or parsed.path not in {"", "/"}
    ):
        raise ValueError("coordinator_url must be a plain HTTP(S) origin")
    if parsed.scheme == "http" and hostname not in {"127.0.0.1", "::1"}:
        raise ValueError(
            "plain HTTP is allowed only for literal 127.0.0.1 or ::1 addresses"
        )
    return cleaned.rstrip("/")


class AgentSettings(BaseSettings):
    """Runtime settings for the Worker Agent."""

    model_config = SettingsConfigDict(
        env_prefix="OPENCOMPUTE_AGENT_",
        extra="ignore",
    )

    coordinator_url: str = Field(
        default="http://127.0.0.1:8000",
        description="Base URL of the Coordinator.",
    )
    ca_bundle: Path | None = Field(
        default=None,
        description="Optional private CA bundle used to verify an HTTPS Coordinator.",
    )
    credential_path: Path | None = Field(
        default=None,
        description="Private path for the persisted worker bearer credential.",
    )
    offline_buffer_path: Path | None = Field(
        default=None,
        description="Private path for metrics collected while the Coordinator is unavailable.",
    )
    offline_buffer_max_samples: int = Field(
        default=256,
        ge=1,
        le=10_000,
        description="Maximum local metric samples retained while offline.",
    )
    offline_mode: bool = Field(
        default=True,
        description="Keep sampling and retrying through transient Coordinator outages.",
    )
    worker_id: str = Field(
        default_factory=generate_worker_id,
        pattern=WORKER_ID_PATTERN,
        description=(
            "Unique worker ID used with the Coordinator. By default it is a "
            "stable hash derived from a local machine identifier."
        ),
    )
    display_name: str = Field(
        default="OpenCompute worker",
        min_length=1,
        max_length=100,
    )
    simulated: bool = Field(
        default=False,
        description="True only for simulated workers; real PCs use false.",
    )
    tags: list[Tag] = Field(default_factory=list, max_length=20)
    heartbeat_interval_seconds: float = Field(
        default=5.0,
        gt=0,
        description=(
            "Seconds between heartbeats. Must be shorter than the Coordinator "
            "heartbeat timeout (15 seconds by default)."
        ),
    )
    retry_interval_seconds: float = Field(
        default=5.0,
        gt=0,
        description="Seconds to wait before retrying a failed registration.",
    )
    max_retry_attempts: int = Field(
        default=5,
        ge=1,
        le=20,
        description="Maximum consecutive transient heartbeat failures before stopping.",
    )
    max_retry_delay_seconds: float = Field(
        default=60.0,
        gt=0,
        le=3600,
        description="Maximum exponential retry delay for transient failures.",
    )
    request_timeout_seconds: float = Field(
        default=5.0,
        gt=0,
        description="HTTP timeout for Coordinator requests.",
    )
    monitor_enabled: bool = Field(
        default=True,
        description="Whether to sample live CPU, RAM and GPU usage.",
    )
    max_cpu_percent: float = Field(
        default=90.0,
        gt=0,
        le=100,
        description="CPU utilization above which the worker stops accepting tasks.",
    )
    max_memory_percent: float = Field(
        default=90.0,
        gt=0,
        le=100,
        description="RAM utilization above which the worker stops accepting tasks.",
    )
    max_gpu_percent: float = Field(
        default=90.0,
        gt=0,
        le=100,
        description="GPU utilization above which the worker stops accepting tasks.",
    )
    max_vram_percent: float = Field(
        default=90.0,
        gt=0,
        le=100,
        description="VRAM utilization above which the worker stops accepting tasks.",
    )

    @field_validator("coordinator_url")
    @classmethod
    def validate_coordinator_url(cls, value: str) -> str:
        """Require verified HTTPS or literal loopback HTTP."""
        return validate_coordinator_url(value)

    @field_validator("ca_bundle")
    @classmethod
    def validate_ca_bundle(cls, value: Path | None) -> Path | None:
        """Require an existing regular CA file when a custom bundle is set."""
        if value is not None and (value.is_symlink() or not value.is_file()):
            raise ValueError("ca_bundle must be a regular, non-symlink file")
        return value
