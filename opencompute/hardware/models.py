"""Typed hardware information models.

These models are deliberately separate from the Coordinator registration
models in ``opencompute.coordinator.models``. The Coordinator describes what a
worker *claims*; these models describe what the detector *observed*.

All memory values are in MB. Unavailable measurements are ``None`` rather than
guessed values.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class _HardwareModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class CpuInfo(_HardwareModel):
    """CPU information, with any field possibly unavailable."""

    model: str | None = Field(
        default=None,
        max_length=200,
        description="Human-readable CPU model name, if it could be read.",
        examples=["AMD Ryzen 5 5600 6-Core Processor"],
    )
    physical_cores: int | None = Field(
        default=None,
        ge=1,
        le=4096,
        description="Physical core count, if reported.",
        examples=[6],
    )
    logical_cores: int | None = Field(
        default=None,
        ge=1,
        le=16384,
        description="Logical core (hardware thread) count, if reported.",
        examples=[12],
    )


class MemoryInfo(_HardwareModel):
    """Physical RAM information in MB.

    This is physical memory from ``psutil.virtual_memory()``, not swap space.
    """

    total_mb: int | None = Field(default=None, ge=0, examples=[16270])
    available_mb: int | None = Field(default=None, ge=0, examples=[1700])
    used_mb: int | None = Field(default=None, ge=0, examples=[14570])
    utilization_percent: float | None = Field(
        default=None,
        ge=0,
        le=100,
        description="Percentage of physical RAM currently in use.",
        examples=[89.6],
    )


class GpuInfo(_HardwareModel):
    """One GPU. Multiple GPUs are returned as a list."""

    index: int = Field(ge=0, description="Zero-based GPU index.", examples=[0])
    name: str | None = Field(
        default=None,
        min_length=1,
        max_length=200,
        description="GPU model name, if reported.",
        examples=["NVIDIA GeForce RTX 4060"],
    )
    vendor: str = Field(
        default="nvidia",
        min_length=1,
        max_length=32,
        description="GPU vendor. NVIDIA is the only backend implemented so far.",
        examples=["nvidia"],
    )
    total_vram_mb: int | None = Field(default=None, ge=0, examples=[8188])
    free_vram_mb: int | None = Field(default=None, ge=0, examples=[6874])
    used_vram_mb: int | None = Field(default=None, ge=0, examples=[1084])
    utilization_percent: float | None = Field(
        default=None,
        ge=0,
        le=100,
        description="GPU compute utilization, if reported.",
        examples=[8.0],
    )
    memory_utilization_percent: float | None = Field(
        default=None,
        ge=0,
        le=100,
        description="GPU memory utilization, if reported.",
        examples=[3.0],
    )
    source: Literal["nvml", "nvidia-smi"] = Field(
        description="How the values were obtained. Makes the evidence explicit.",
    )


class HardwareInfo(_HardwareModel):
    """A complete hardware snapshot for one computer."""

    cpu: CpuInfo = Field(default_factory=CpuInfo)
    memory: MemoryInfo = Field(default_factory=MemoryInfo)
    gpus: list[GpuInfo] = Field(default_factory=list)
