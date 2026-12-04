"""Validation tests for the hardware models."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from opencompute.hardware.models import (
    CpuInfo,
    GpuInfo,
    HardwareInfo,
    MemoryInfo,
)


def test_empty_hardware_snapshot_is_valid() -> None:
    hardware = HardwareInfo()

    assert hardware.cpu == CpuInfo()
    assert hardware.memory == MemoryInfo()
    assert hardware.gpus == []


def test_gpu_requires_a_source() -> None:
    with pytest.raises(ValidationError):
        GpuInfo(index=0)  # type: ignore[call-arg]


def test_gpu_rejects_invalid_percentages_and_memory() -> None:
    with pytest.raises(ValidationError):
        GpuInfo(index=0, source="nvml", utilization_percent=101)
    with pytest.raises(ValidationError):
        GpuInfo(index=0, source="nvml", total_vram_mb=-1)


def test_models_reject_negative_values() -> None:
    with pytest.raises(ValidationError):
        MemoryInfo(total_mb=-1)
    with pytest.raises(ValidationError):
        CpuInfo(physical_cores=0)


def test_models_reject_unknown_fields() -> None:
    with pytest.raises(ValidationError):
        MemoryInfo(total_mb=1024, made_up=1)  # type: ignore[call-arg]
