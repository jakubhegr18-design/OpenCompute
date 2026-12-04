"""Physical RAM detection tests with mocked psutil data."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from opencompute.hardware import memory

GIB = 1024 * 1024 * 1024


def test_detect_memory_converts_bytes_to_mb(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        memory.psutil,
        "virtual_memory",
        lambda: SimpleNamespace(
            total=16 * GIB,
            available=2 * GIB,
            used=14 * GIB,
            percent=87.5,
        ),
    )

    info = memory.detect_memory()

    assert info.total_mb == 16384
    assert info.available_mb == 2048
    assert info.used_mb == 14336
    assert info.utilization_percent == 87.5


def test_detect_memory_returns_empty_info_on_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def failing_virtual_memory() -> object:
        raise RuntimeError("psutil failed")

    monkeypatch.setattr(memory.psutil, "virtual_memory", failing_virtual_memory)

    info = memory.detect_memory()

    assert info.total_mb is None
    assert info.available_mb is None
    assert info.used_mb is None
    assert info.utilization_percent is None


def test_detect_memory_ignores_invalid_values(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        memory.psutil,
        "virtual_memory",
        lambda: SimpleNamespace(
            total=-1,
            available="unknown",
            used=None,
            percent=150,
        ),
    )

    info = memory.detect_memory()

    assert info.total_mb is None
    assert info.available_mb is None
    assert info.used_mb is None
    assert info.utilization_percent is None
