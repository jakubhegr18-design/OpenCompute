"""Tests for the top-level detector's fault isolation."""

from __future__ import annotations

from typing import Any

import pytest

from opencompute.hardware import detector
from opencompute.hardware.models import CpuInfo, GpuInfo, HardwareInfo, MemoryInfo


def test_detector_combines_all_components(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        detector,
        "detect_cpu",
        lambda: CpuInfo(model="Test CPU", physical_cores=4, logical_cores=8),
    )
    monkeypatch.setattr(
        detector,
        "detect_memory",
        lambda: MemoryInfo(total_mb=16384, available_mb=8192),
    )
    monkeypatch.setattr(
        detector,
        "detect_nvidia_gpus",
        lambda: [GpuInfo(index=0, source="nvidia-smi")],
    )

    hardware = detector.detect_hardware()

    assert hardware.cpu.model == "Test CPU"
    assert hardware.memory.total_mb == 16384
    assert len(hardware.gpus) == 1


def test_gpu_failure_does_not_break_cpu_or_memory(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(detector, "detect_cpu", lambda: CpuInfo(model="Test CPU"))
    monkeypatch.setattr(
        detector,
        "detect_memory",
        lambda: MemoryInfo(total_mb=8192),
    )

    def failing_gpu_detection() -> Any:
        raise RuntimeError("GPU exploded")

    monkeypatch.setattr(detector, "detect_nvidia_gpus", failing_gpu_detection)

    hardware = detector.detect_hardware()

    assert hardware.cpu.model == "Test CPU"
    assert hardware.memory.total_mb == 8192
    assert hardware.gpus == []


def test_cpu_failure_does_not_break_memory(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def failing_cpu_detection() -> Any:
        raise RuntimeError("CPU exploded")

    monkeypatch.setattr(detector, "detect_cpu", failing_cpu_detection)
    monkeypatch.setattr(
        detector,
        "detect_memory",
        lambda: MemoryInfo(total_mb=8192),
    )
    monkeypatch.setattr(detector, "detect_nvidia_gpus", lambda: [])

    hardware = detector.detect_hardware()

    assert hardware.cpu == CpuInfo()
    assert hardware.memory.total_mb == 8192


def test_detector_never_raises_when_every_component_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def failing() -> Any:
        raise RuntimeError("unavailable")

    monkeypatch.setattr(detector, "detect_cpu", failing)
    monkeypatch.setattr(detector, "detect_memory", failing)
    monkeypatch.setattr(detector, "detect_nvidia_gpus", failing)

    hardware = detector.detect_hardware()

    assert hardware == HardwareInfo()
