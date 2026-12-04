"""CPU detection tests with mocked system information."""

from __future__ import annotations

from typing import Any

import pytest

from opencompute.hardware import cpu


def test_detect_cpu_reads_model_and_core_counts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(cpu, "_cpu_model_name", lambda: "Test CPU 9000")
    monkeypatch.setattr(
        cpu.psutil,
        "cpu_count",
        lambda logical=True: 12 if logical else 6,
    )

    info = cpu.detect_cpu()

    assert info.model == "Test CPU 9000"
    assert info.physical_cores == 6
    assert info.logical_cores == 12


def test_detect_cpu_handles_missing_information(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(cpu, "_cpu_model_name", lambda: None)
    monkeypatch.setattr(cpu.psutil, "cpu_count", lambda logical=True: None)

    info = cpu.detect_cpu()

    assert info.model is None
    assert info.physical_cores is None
    assert info.logical_cores is None


def test_detect_cpu_survives_psutil_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cpu, "_cpu_model_name", lambda: "Test CPU")

    def failing_cpu_count(logical: bool = True) -> Any:
        raise RuntimeError("psutil failed")

    monkeypatch.setattr(cpu.psutil, "cpu_count", failing_cpu_count)

    info = cpu.detect_cpu()

    assert info.model == "Test CPU"
    assert info.physical_cores is None
    assert info.logical_cores is None


def test_detect_cpu_ignores_zero_counts(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cpu, "_cpu_model_name", lambda: "Test CPU")
    monkeypatch.setattr(cpu.psutil, "cpu_count", lambda logical=True: 0)

    info = cpu.detect_cpu()

    assert info.physical_cores is None
    assert info.logical_cores is None
