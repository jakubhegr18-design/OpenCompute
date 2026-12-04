"""NVIDIA GPU detection tests using mocked NVML and nvidia-smi output."""

from __future__ import annotations

import subprocess
from types import SimpleNamespace
from typing import Any

import pytest

from opencompute.hardware.gpu import nvidia

GIB = 1024 * 1024 * 1024


class FakeNVML:
    """Minimal stand-in for the pynvml module."""

    def __init__(
        self,
        *,
        count: int = 1,
        name: object = b"NVIDIA Fake GPU",
        fail_memory: bool = False,
    ) -> None:
        self.count = count
        self.name = name
        self.fail_memory = fail_memory
        self.shutdown_called = False

    def nvmlInit(self) -> None:
        return None

    def nvmlDeviceGetCount(self) -> int:
        return self.count

    def nvmlDeviceGetHandleByIndex(self, index: int) -> int:
        return index

    def nvmlDeviceGetName(self, handle: int) -> object:
        return self.name

    def nvmlDeviceGetMemoryInfo(self, handle: int) -> Any:
        if self.fail_memory:
            raise RuntimeError("memory query failed")
        return SimpleNamespace(total=8 * GIB, free=6 * GIB, used=2 * GIB)

    def nvmlDeviceGetUtilizationRates(self, handle: int) -> Any:
        return SimpleNamespace(gpu=25, memory=12.5)

    def nvmlShutdown(self) -> None:
        self.shutdown_called = True


def completed(stdout: str, returncode: int = 0) -> subprocess.CompletedProcess[str]:
    return subprocess.CompletedProcess(
        args=["nvidia-smi"],
        returncode=returncode,
        stdout=stdout,
        stderr="",
    )


def test_uses_nvml_when_available(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_nvml = FakeNVML()
    monkeypatch.setattr(nvidia, "_load_nvml", lambda: fake_nvml)

    def unexpected_smi_call() -> Any:
        raise AssertionError("nvidia-smi must not run when NVML succeeds")

    monkeypatch.setattr(nvidia, "_run_nvidia_smi", unexpected_smi_call)

    gpus = nvidia.detect_nvidia_gpus()

    assert len(gpus) == 1
    gpu = gpus[0]
    assert gpu.index == 0
    assert gpu.name == "NVIDIA Fake GPU"
    assert gpu.total_vram_mb == 8192
    assert gpu.free_vram_mb == 6144
    assert gpu.used_vram_mb == 2048
    assert gpu.utilization_percent == 25.0
    assert gpu.memory_utilization_percent == 12.5
    assert gpu.source == "nvml"
    assert fake_nvml.shutdown_called is True


def test_nvml_no_gpus_returns_empty_without_smi(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_nvml = FakeNVML(count=0)
    monkeypatch.setattr(nvidia, "_load_nvml", lambda: fake_nvml)

    def unexpected_smi_call() -> Any:
        raise AssertionError("nvidia-smi must not run when NVML reports no GPUs")

    monkeypatch.setattr(nvidia, "_run_nvidia_smi", unexpected_smi_call)

    assert nvidia.detect_nvidia_gpus() == []
    assert fake_nvml.shutdown_called is True


def test_nvml_partial_failure_still_returns_gpu(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_nvml = FakeNVML(fail_memory=True)
    monkeypatch.setattr(nvidia, "_load_nvml", lambda: fake_nvml)

    gpus = nvidia.detect_nvidia_gpus()

    assert len(gpus) == 1
    assert gpus[0].name == "NVIDIA Fake GPU"
    assert gpus[0].total_vram_mb is None
    assert gpus[0].utilization_percent == 25.0
    assert gpus[0].source == "nvml"


def test_nvml_failure_falls_back_to_nvidia_smi(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class BrokenNVML:
        def nvmlInit(self) -> None:
            raise RuntimeError("driver unavailable")

    monkeypatch.setattr(nvidia, "_load_nvml", lambda: BrokenNVML())
    monkeypatch.setattr(
        nvidia,
        "_run_nvidia_smi",
        lambda: completed("0, Fallback GPU, 8192, 7000, 1192, 5, 2\n"),
    )

    gpus = nvidia.detect_nvidia_gpus()

    assert len(gpus) == 1
    assert gpus[0].name == "Fallback GPU"
    assert gpus[0].source == "nvidia-smi"


def test_missing_nvidia_smi_returns_empty(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(nvidia, "_load_nvml", lambda: None)

    def missing(*args: object, **kwargs: object) -> Any:
        raise FileNotFoundError("nvidia-smi not found")

    monkeypatch.setattr(nvidia.subprocess, "run", missing)

    assert nvidia.detect_nvidia_gpus() == []


def test_nvidia_smi_timeout_returns_empty(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(nvidia, "_load_nvml", lambda: None)

    def timeout(*args: object, **kwargs: object) -> Any:
        raise subprocess.TimeoutExpired(cmd="nvidia-smi", timeout=5)

    monkeypatch.setattr(nvidia.subprocess, "run", timeout)

    assert nvidia.detect_nvidia_gpus() == []


def test_nvidia_smi_nonzero_exit_returns_empty(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(nvidia, "_load_nvml", lambda: None)
    monkeypatch.setattr(
        nvidia,
        "_run_nvidia_smi",
        lambda: completed("driver error", returncode=9),
    )

    assert nvidia.detect_nvidia_gpus() == []


def test_invalid_nvidia_smi_output_returns_empty(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(nvidia, "_load_nvml", lambda: None)
    monkeypatch.setattr(
        nvidia,
        "_run_nvidia_smi",
        lambda: completed("this is not,valid\n0, only, four, fields\n"),
    )

    assert nvidia.detect_nvidia_gpus() == []


def test_one_nvidia_gpu_is_parsed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(nvidia, "_load_nvml", lambda: None)
    monkeypatch.setattr(
        nvidia,
        "_run_nvidia_smi",
        lambda: completed("0, NVIDIA GeForce RTX 4060, 8188, 6874, 1314, 8, 3\n"),
    )

    gpus = nvidia.detect_nvidia_gpus()

    assert len(gpus) == 1
    gpu = gpus[0]
    assert gpu.index == 0
    assert gpu.name == "NVIDIA GeForce RTX 4060"
    assert gpu.total_vram_mb == 8188
    assert gpu.free_vram_mb == 6874
    assert gpu.used_vram_mb == 1314
    assert gpu.utilization_percent == 8.0
    assert gpu.memory_utilization_percent == 3.0
    assert gpu.source == "nvidia-smi"


def test_multiple_nvidia_gpus_are_sorted(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(nvidia, "_load_nvml", lambda: None)
    monkeypatch.setattr(
        nvidia,
        "_run_nvidia_smi",
        lambda: completed(
            "1, Second GPU, 8192, 8000, 192, 1, 2\n"
            "0, First GPU, 16384, 12000, 4384, 4, 5\n"
        ),
    )

    gpus = nvidia.detect_nvidia_gpus()

    assert [gpu.index for gpu in gpus] == [0, 1]
    assert [gpu.name for gpu in gpus] == ["First GPU", "Second GPU"]


def test_missing_optional_nvidia_smi_measurements(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(nvidia, "_load_nvml", lambda: None)
    monkeypatch.setattr(
        nvidia,
        "_run_nvidia_smi",
        lambda: completed("0, NVIDIA GPU, 8188, [N/A], [N/A], [N/A], [N/A]\n"),
    )

    gpu = nvidia.detect_nvidia_gpus()[0]

    assert gpu.total_vram_mb == 8188
    assert gpu.free_vram_mb is None
    assert gpu.used_vram_mb is None
    assert gpu.utilization_percent is None
    assert gpu.memory_utilization_percent is None


def test_invalid_percentages_become_none(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(nvidia, "_load_nvml", lambda: None)
    monkeypatch.setattr(
        nvidia,
        "_run_nvidia_smi",
        lambda: completed("0, NVIDIA GPU, 8188, 6000, 2188, 250, -1\n"),
    )

    gpu = nvidia.detect_nvidia_gpus()[0]

    assert gpu.utilization_percent is None
    assert gpu.memory_utilization_percent is None


def test_empty_nvidia_smi_output_returns_empty(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(nvidia, "_load_nvml", lambda: None)
    monkeypatch.setattr(nvidia, "_run_nvidia_smi", lambda: completed(""))

    assert nvidia.detect_nvidia_gpus() == []
