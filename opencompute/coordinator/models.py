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


class WorkerStatus(StrEnum):
    """Lifecycle state of a worker.

    ``OFFLINE`` is defined now so the public model stays stable when heartbeat
    tracking and offline detection are added in Phase 2, part 2.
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
    agent_version: str | None = Field(
        default=None,
        min_length=1,
        max_length=50,
        examples=["0.1.0"],
    )


class Worker(WorkerRegistration):
    """A registered worker as stored and returned by the Coordinator."""

    status: WorkerStatus = Field(default=WorkerStatus.ONLINE, examples=["online"])
    registered_at: datetime = Field(
        description="UTC timestamp when the worker first registered."
    )
    last_seen_at: datetime = Field(
        description=(
            "UTC timestamp of the last contact. Heartbeats will update this in "
            "Phase 2, part 2."
        )
    )
