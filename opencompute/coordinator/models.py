"""Pydantic models for the OpenCompute Coordinator API.

These models define the public contract between worker agents and the
Coordinator. They are kept separate from storage so that the in-memory store
can later be replaced by a database without changing the API.
"""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, model_validator

# Lower-case identifiers keep URLs predictable and make it harder to inject
# unexpected characters into paths or logs.
WORKER_ID_PATTERN = r"^[a-z0-9][a-z0-9._-]{0,63}$"

Tag = Annotated[
    str,
    Field(min_length=1, max_length=32, pattern=r"^[a-z0-9._:-]+$"),
]

Percent = Annotated[float, Field(ge=0, le=100)]


class WorkerStatus(StrEnum):
    """Lifecycle state of a worker.

    ``OFFLINE`` is set by the background monitor when a worker stops sending
    heartbeats. A later heartbeat marks it online again.
    """

    ONLINE = "online"
    OFFLINE = "offline"


class HardwareInfo(BaseModel):
    """Hardware that a worker is willing to contribute."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    cpu_model: str = Field(
        min_length=1,
        max_length=200,
        examples=["AMD Ryzen 5 5600 6-Core Processor"],
    )
    physical_cores: int = Field(ge=1, le=1024, examples=[6])
    logical_cores: int = Field(ge=1, le=4096, examples=[12])
    total_ram_mb: int = Field(ge=256, le=16_000_000, examples=[16384])
    gpu_model: str | None = Field(
        default=None,
        min_length=1,
        max_length=200,
        examples=["NVIDIA GeForce RTX 4060"],
    )
    vram_mb: int | None = Field(default=None, ge=0, le=10_000_000, examples=[8188])

    @model_validator(mode="after")
    def validate_consistency(self) -> HardwareInfo:
        """Reject hardware descriptions that cannot be true."""
        if self.logical_cores < self.physical_cores:
            raise ValueError(
                "logical_cores must be greater than or equal to physical_cores"
            )
        if self.vram_mb is not None and self.gpu_model is None:
            raise ValueError("gpu_model is required when vram_mb is provided")
        return self


class WorkerLimits(BaseModel):
    """Resource thresholds a worker agrees to stay within.

    These are self-imposed limits declared by the worker agent. They do not
    throttle anything yet; they let the Coordinator mark a worker as no longer
    accepting tasks when a live sample exceeds a threshold.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    max_cpu_percent: float = Field(
        default=90.0,
        gt=0,
        le=100,
        examples=[90.0],
        description="Highest CPU utilization the worker accepts for new tasks.",
    )
    max_memory_percent: float = Field(
        default=90.0,
        gt=0,
        le=100,
        examples=[90.0],
        description="Highest RAM utilization the worker accepts for new tasks.",
    )
    max_gpu_percent: float = Field(
        default=90.0,
        gt=0,
        le=100,
        examples=[90.0],
        description="Highest GPU utilization the worker accepts for new tasks.",
    )
    max_vram_percent: float = Field(
        default=90.0,
        gt=0,
        le=100,
        examples=[90.0],
        description="Highest VRAM utilization the worker accepts for new tasks.",
    )

    def allows(self, metrics: WorkerMetrics) -> bool:
        """Return whether a live sample is inside all configured limits.

        A missing measurement is ignored rather than treated as a failure, so
        a machine without a GPU is not excluded by GPU limits.
        """
        checks = (
            (metrics.cpu_percent, self.max_cpu_percent),
            (metrics.memory_percent, self.max_memory_percent),
            (metrics.gpu_utilization_percent, self.max_gpu_percent),
            (metrics.vram_percent, self.max_vram_percent),
        )
        return all(value is None or value <= limit for value, limit in checks)


class WorkerMetrics(BaseModel):
    """A live resource sample sent with a heartbeat.

    Every value is optional and ``None`` means "not measured", never zero.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    cpu_percent: Percent | None = Field(
        default=None,
        examples=[23.5],
        description="CPU utilization since the previous sample.",
    )
    memory_percent: Percent | None = Field(
        default=None,
        examples=[61.2],
        description="Physical RAM utilization at sample time.",
    )
    memory_used_mb: int | None = Field(
        default=None,
        ge=0,
        examples=[9950],
        description="Physical RAM in use, in MB.",
    )
    gpu_utilization_percent: Percent | None = Field(
        default=None,
        examples=[7.0],
        description="First GPU compute utilization at sample time.",
    )
    vram_percent: Percent | None = Field(
        default=None,
        examples=[14.8],
        description="First GPU VRAM utilization at sample time.",
    )
    vram_used_mb: int | None = Field(
        default=None,
        ge=0,
        examples=[1210],
        description="First GPU VRAM in use, in MB.",
    )
    sampled_at: datetime = Field(
        description="UTC timestamp when this sample was taken."
    )


class WorkerRegistration(BaseModel):
    """Data a worker sends to register with the Coordinator."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    worker_id: str = Field(pattern=WORKER_ID_PATTERN, examples=["pc1-sim-01"])
    display_name: str = Field(
        min_length=1,
        max_length=100,
        examples=["Simulated RTX 4060 worker"],
    )
    simulated: bool = Field(
        examples=[True],
        description=(
            "True for virtual/simulated workers running on PC1, False for a "
            "real computer. This keeps simulations clearly distinguishable."
        ),
    )
    hardware: HardwareInfo
    tags: list[Tag] = Field(default_factory=list, max_length=20)
    limits: WorkerLimits = Field(
        default_factory=WorkerLimits,
        description="Self-imposed resource thresholds for accepting new tasks.",
    )
    agent_version: str | None = Field(
        default=None,
        min_length=1,
        max_length=50,
        examples=["0.1.0"],
    )


class Worker(WorkerRegistration):
    """A registered worker as stored and returned by the Coordinator."""

    status: WorkerStatus = Field(default=WorkerStatus.ONLINE, examples=["online"])
    metrics: WorkerMetrics | None = Field(
        default=None,
        description="Most recent live resource sample, if the agent sent one.",
    )
    accepting_tasks: bool = Field(
        default=True,
        description=(
            "False when the latest sample exceeded a worker limit. The "
            "Coordinator does not throttle work yet; this is advisory."
        ),
    )
    registered_at: datetime = Field(
        description="UTC timestamp when the worker first registered."
    )
    last_seen_at: datetime = Field(
        description="UTC timestamp of the last heartbeat or registration."
    )


class WorkerHeartbeat(BaseModel):
    """Optional body of a heartbeat, carrying a live resource sample."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    metrics: WorkerMetrics | None = Field(
        default=None,
        description="Live sample to store with this heartbeat.",
    )


class RoutingRequirements(BaseModel):
    """Advisory hardware requirements used to find eligible workers."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    min_cpu_cores: int = Field(default=0, ge=0, le=4096)
    min_ram_mb: int = Field(default=0, ge=0, le=16_000_000)
    min_vram_mb: int = Field(default=0, ge=0, le=10_000_000)
    required_tags: list[Tag] = Field(default_factory=list, max_length=20)


class WorkerRouteCandidate(BaseModel):
    """One eligible worker and its best measured headroom estimate."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    worker_id: str
    headroom_percent: Percent | None = Field(
        description="Remaining headroom based on the busiest fresh measurement.",
    )
    unknown_metrics: list[str] = Field(
        default_factory=list,
        description="Measurements unavailable or too old to use for ranking.",
    )


class WorkerRouteExclusion(BaseModel):
    """A worker excluded from an advisory recommendation and why."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    worker_id: str
    reason: str


class RoutingResponse(BaseModel):
    """Read-only worker recommendation; it does not reserve or assign work."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    recommended_worker_id: str | None
    candidates: list[WorkerRouteCandidate]
    excluded: list[WorkerRouteExclusion]
    advisory: bool = True


class WorkerEnrollmentResponse(Worker):
    """One-time response carrying a newly created worker credential."""

    worker_credential: str = Field(repr=False)


class AdminEnrollmentRequest(BaseModel):
    """Create a short-lived enrollment token for one known worker identity."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    worker_id: str = Field(pattern=WORKER_ID_PATTERN)


class AdminEnrollmentResponse(BaseModel):
    """Plain enrollment token shown once to the authenticated administrator."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    enrollment_token: str = Field(repr=False)
    expires_at: datetime


class AdminCredentialResponse(BaseModel):
    """One-time admin credential bootstrap or rotation response."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    admin_credential: str = Field(repr=False)


class AuditEvent(BaseModel):
    """Redacted security event returned to an administrator."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    occurred_at: datetime
    event_type: str
    worker_id: str | None = None
    remote_address: str | None = None
    request_id: str | None = None
    reason_code: str | None = None
