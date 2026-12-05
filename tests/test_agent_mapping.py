"""Tests for mapping detected hardware to a Coordinator registration."""

from __future__ import annotations

import pytest

from opencompute.agent.config import AgentSettings
from opencompute.agent.mapping import (
    InvalidHardwareError,
    MissingHardwareError,
    build_registration,
)
from opencompute.hardware.models import CpuInfo, GpuInfo, HardwareInfo, MemoryInfo


def make_settings(**overrides: object) -> AgentSettings:
    return AgentSettings(_env_file=None, **overrides)


def make_hardware(gpus: list[GpuInfo] | None = None) -> HardwareInfo:
    return HardwareInfo(
        cpu=CpuInfo(model="Test CPU", physical_cores=4, logical_cores=8),
        memory=MemoryInfo(total_mb=16384),
        gpus=gpus or [],
    )


def test_builds_registration_from_full_hardware() -> None:
    hardware = make_hardware(
        [
            GpuInfo(
                index=0,
                name="NVIDIA Test GPU",
                total_vram_mb=8192,
                source="nvidia-smi",
            )
        ]
    )

    registration = build_registration(
        hardware,
        make_settings(worker_id="test-worker", tags=["gpu", "local"]),
    )

    assert registration.worker_id == "test-worker"
    assert registration.simulated is False
    assert registration.tags == ["gpu", "local"]
    assert registration.agent_version == "0.1.0"
    assert registration.hardware.cpu_model == "Test CPU"
    assert registration.hardware.physical_cores == 4
    assert registration.hardware.logical_cores == 8
    assert registration.hardware.total_ram_mb == 16384
    assert registration.hardware.gpu_model == "NVIDIA Test GPU"
    assert registration.hardware.vram_mb == 8192


def test_configured_limits_are_sent_with_the_registration() -> None:
    registration = build_registration(
        make_hardware(),
        make_settings(
            max_cpu_percent=50,
            max_memory_percent=60,
            max_gpu_percent=70,
            max_vram_percent=80,
        ),
    )

    assert registration.limits.max_cpu_percent == 50.0
    assert registration.limits.max_memory_percent == 60.0
    assert registration.limits.max_gpu_percent == 70.0
    assert registration.limits.max_vram_percent == 80.0


def test_default_limits_are_sent_with_the_registration() -> None:
    registration = build_registration(make_hardware(), make_settings())

    assert registration.limits.max_cpu_percent == 90.0
    assert registration.limits.max_memory_percent == 90.0
    assert registration.limits.max_gpu_percent == 90.0
    assert registration.limits.max_vram_percent == 90.0


def test_no_gpu_registers_without_gpu_fields() -> None:
    registration = build_registration(make_hardware(), make_settings())

    assert registration.hardware.gpu_model is None
    assert registration.hardware.vram_mb is None


def test_first_gpu_is_used_for_the_single_gpu_contract() -> None:
    hardware = make_hardware(
        [
            GpuInfo(index=0, name="First GPU", total_vram_mb=8192, source="nvml"),
            GpuInfo(index=1, name="Second GPU", total_vram_mb=16384, source="nvml"),
        ]
    )

    registration = build_registration(hardware, make_settings())

    assert registration.hardware.gpu_model == "First GPU"
    assert registration.hardware.vram_mb == 8192


def test_gpu_without_name_is_omitted() -> None:
    hardware = make_hardware([GpuInfo(index=0, total_vram_mb=8192, source="nvml")])

    registration = build_registration(hardware, make_settings())

    assert registration.hardware.gpu_model is None
    assert registration.hardware.vram_mb is None


def test_gpu_without_vram_keeps_the_name() -> None:
    hardware = make_hardware([GpuInfo(index=0, name="GPU", source="nvml")])

    registration = build_registration(hardware, make_settings())

    assert registration.hardware.gpu_model == "GPU"
    assert registration.hardware.vram_mb is None


def test_missing_required_hardware_is_rejected() -> None:
    hardware = HardwareInfo(
        cpu=CpuInfo(physical_cores=4, logical_cores=8),
        memory=MemoryInfo(total_mb=16384),
    )

    with pytest.raises(MissingHardwareError) as exc_info:
        build_registration(hardware, make_settings())

    assert exc_info.value.fields == ["cpu.model"]


def test_missing_memory_is_rejected() -> None:
    hardware = HardwareInfo(
        cpu=CpuInfo(model="Test CPU", physical_cores=4, logical_cores=8),
        memory=MemoryInfo(),
    )

    with pytest.raises(MissingHardwareError) as exc_info:
        build_registration(hardware, make_settings())

    assert exc_info.value.fields == ["memory.total_mb"]


def test_inconsistent_core_counts_are_rejected() -> None:
    hardware = HardwareInfo(
        cpu=CpuInfo(model="Test CPU", physical_cores=12, logical_cores=6),
        memory=MemoryInfo(total_mb=16384),
    )

    with pytest.raises(InvalidHardwareError):
        build_registration(hardware, make_settings())


def test_implausibly_small_memory_is_rejected() -> None:
    hardware = HardwareInfo(
        cpu=CpuInfo(model="Test CPU", physical_cores=4, logical_cores=8),
        memory=MemoryInfo(total_mb=128),
    )

    with pytest.raises(InvalidHardwareError):
        build_registration(hardware, make_settings())
