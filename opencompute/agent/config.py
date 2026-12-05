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

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from ..coordinator.models import WORKER_ID_PATTERN, Tag
from .machine_id import generate_worker_id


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
        """Require an HTTP(S) URL and remove a trailing slash."""
        cleaned = value.strip()
        if not cleaned.startswith(("http://", "https://")):
            raise ValueError("coordinator_url must start with http:// or https://")
        return cleaned.rstrip("/")
