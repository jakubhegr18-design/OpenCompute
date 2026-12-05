"""Tests for live CPU, RAM and GPU sampling in the Worker Agent."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from opencompute.agent import monitoring
from opencompute.agent.monitoring import ResourceSampler
from opencompute.hardware.models import GpuInfo

MIB = 1024 * 1024


def make_gpu(**overrides: object) -> GpuInfo:
    values: dict[str, object] = {
        "index": 0,
        "name": "Test GPU",
        "total_vram_mb": 8192,
        "used_vram_mb": 4096,
        "utilization_percent": 8.0,
        "source": "nvidia-smi",
    }
    values.update(overrides)
    return GpuInfo(**values)


def patch_cpu(monkeypatch: pytest.MonkeyPatch, value: object) -> None:
    monkeypatch.setattr(
        monitoring.psutil,
        "cpu_percent",
        lambda interval=None: value,
    )


def patch_memory(
    monkeypatch: pytest.MonkeyPatch,
    *,
    percent: object = 61.24,
    used: object = 6500 * MIB,
) -> None:
    monkeypatch.setattr(
        monitoring.psutil,
        "virtual_memory",
        lambda: SimpleNamespace(percent=percent, used=used),
    )


def test_full_sample_reads_cpu_memory_and_first_gpu(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    patch_cpu(monkeypatch, 23.46)
    patch_memory(monkeypatch)
    sampler = ResourceSampler(
        gpu_sampler=lambda: [
            make_gpu(
                total_vram_mb=8188,
                used_vram_mb=4094,
                utilization_percent=8.04,
            )
        ]
    )

    sample = sampler.sample()

    assert sample.cpu_percent == 23.5
    assert sample.memory_percent == 61.2
    assert sample.memory_used_mb == 6500
    assert sample.gpu_utilization_percent == 8.0
    assert sample.vram_percent == 50.0
    assert sample.vram_used_mb == 4094
    assert sample.sampled_at.tzinfo is not None


def test_first_gpu_is_reported_when_several_exist(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    patch_cpu(monkeypatch, 10.0)
    patch_memory(monkeypatch)
    sampler = ResourceSampler(
        gpu_sampler=lambda: [
            make_gpu(name="First", utilization_percent=12.0, used_vram_mb=1024),
            make_gpu(
                index=1,
                name="Second",
                utilization_percent=99.0,
                used_vram_mb=8000,
            ),
        ]
    )

    sample = sampler.sample()

    assert sample.gpu_utilization_percent == 12.0
    assert sample.vram_used_mb == 1024


def test_no_gpu_leaves_gpu_fields_empty(monkeypatch: pytest.MonkeyPatch) -> None:
    patch_cpu(monkeypatch, 10.0)
    patch_memory(monkeypatch)
    sampler = ResourceSampler(gpu_sampler=lambda: [])

    sample = sampler.sample()

    assert sample.gpu_utilization_percent is None
    assert sample.vram_percent is None
    assert sample.vram_used_mb is None
    assert sample.cpu_percent == 10.0
    assert sample.memory_percent == 61.2


def test_gpu_sampler_failure_keeps_other_measurements(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    patch_cpu(monkeypatch, 10.0)
    patch_memory(monkeypatch)

    def failing_gpu_sampler() -> list[GpuInfo]:
        raise RuntimeError("nvidia-smi failed")

    sample = ResourceSampler(gpu_sampler=failing_gpu_sampler).sample()

    assert sample.cpu_percent == 10.0
    assert sample.memory_percent == 61.2
    assert sample.gpu_utilization_percent is None
    assert sample.vram_percent is None


def test_cpu_failure_keeps_memory_and_gpu(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def failing_cpu(interval: float | None = None) -> float:
        raise OSError("cpu unavailable")

    monkeypatch.setattr(monitoring.psutil, "cpu_percent", failing_cpu)
    patch_memory(monkeypatch)
    sampler = ResourceSampler(gpu_sampler=lambda: [make_gpu()])

    sample = sampler.sample()

    assert sample.cpu_percent is None
    assert sample.memory_percent == 61.2
    assert sample.gpu_utilization_percent == 8.0


def test_memory_failure_keeps_cpu_and_gpu(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    patch_cpu(monkeypatch, 10.0)

    def failing_memory() -> object:
        raise OSError("memory unavailable")

    monkeypatch.setattr(monitoring.psutil, "virtual_memory", failing_memory)
    sampler = ResourceSampler(gpu_sampler=lambda: [make_gpu()])

    sample = sampler.sample()

    assert sample.cpu_percent == 10.0
    assert sample.memory_percent is None
    assert sample.memory_used_mb is None
    assert sample.gpu_utilization_percent == 8.0


def test_gpu_without_vram_keeps_utilization_but_skips_percent(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    patch_cpu(monkeypatch, 10.0)
    patch_memory(monkeypatch)
    sampler = ResourceSampler(
        gpu_sampler=lambda: [make_gpu(total_vram_mb=None, used_vram_mb=None)]
    )

    sample = sampler.sample()

    assert sample.gpu_utilization_percent == 8.0
    assert sample.vram_percent is None
    assert sample.vram_used_mb is None


@pytest.mark.parametrize("value", [-1.0, 100.1, float("nan"), float("inf")])
def test_out_of_range_cpu_values_are_ignored(
    monkeypatch: pytest.MonkeyPatch,
    value: float,
) -> None:
    patch_cpu(monkeypatch, value)
    patch_memory(monkeypatch)

    sample = ResourceSampler(gpu_sampler=lambda: []).sample()

    assert sample.cpu_percent is None


def test_out_of_range_memory_percent_is_ignored(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    patch_cpu(monkeypatch, 10.0)
    patch_memory(monkeypatch, percent=101.0)

    sample = ResourceSampler(gpu_sampler=lambda: []).sample()

    assert sample.memory_percent is None
    assert sample.memory_used_mb == 6500


def test_negative_memory_usage_is_ignored(monkeypatch: pytest.MonkeyPatch) -> None:
    patch_cpu(monkeypatch, 10.0)
    patch_memory(monkeypatch, used=-1)

    sample = ResourceSampler(gpu_sampler=lambda: []).sample()

    assert sample.memory_used_mb is None
