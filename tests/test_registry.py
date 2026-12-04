"""Unit tests for the worker registry and storage layer."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest
from pydantic import ValidationError

from opencompute.coordinator.models import (
    HardwareInfo,
    WorkerRegistration,
    WorkerStatus,
)
from opencompute.coordinator.registry import WorkerRegistry
from opencompute.coordinator.store import DuplicateWorkerError, InMemoryWorkerStore


def make_registration(
    worker_id: str = "sim-01",
    *,
    simulated: bool = True,
) -> WorkerRegistration:
    return WorkerRegistration(
        worker_id=worker_id,
        display_name="Test worker",
        simulated=simulated,
        hardware=HardwareInfo(
            cpu_model="Test CPU",
            physical_cores=4,
            logical_cores=8,
            total_ram_mb=8192,
            gpu_model="Test GPU",
            vram_mb=4096,
        ),
    )


def test_register_sets_status_and_timestamps() -> None:
    registry = WorkerRegistry(InMemoryWorkerStore())
    now = datetime(2026, 1, 2, 3, 4, 5, tzinfo=timezone.utc)

    worker = registry.register(make_registration(), now=now)

    assert worker.status is WorkerStatus.ONLINE
    assert worker.registered_at == now
    assert worker.last_seen_at == now
    assert worker.simulated is True


def test_register_rejects_duplicate_worker_id() -> None:
    registry = WorkerRegistry(InMemoryWorkerStore())
    registry.register(make_registration("sim-01"))

    with pytest.raises(DuplicateWorkerError, match="sim-01"):
        registry.register(make_registration("sim-01"))


def test_get_and_list_workers() -> None:
    registry = WorkerRegistry(InMemoryWorkerStore())
    first = registry.register(make_registration("sim-01"))
    second = registry.register(make_registration("sim-02"))

    assert registry.get("sim-01") == first
    assert registry.get("missing") is None
    # Registration order is preserved, which keeps the API predictable.
    assert registry.list_workers() == [first, second]


def test_hardware_rejects_more_physical_than_logical_cores() -> None:
    with pytest.raises(ValidationError, match="logical_cores"):
        HardwareInfo(
            cpu_model="Test CPU",
            physical_cores=8,
            logical_cores=4,
            total_ram_mb=8192,
        )


def test_hardware_rejects_vram_without_gpu_model() -> None:
    with pytest.raises(ValidationError, match="gpu_model"):
        HardwareInfo(
            cpu_model="Test CPU",
            physical_cores=4,
            logical_cores=8,
            total_ram_mb=8192,
            vram_mb=4096,
        )


def test_registered_worker_is_immutable() -> None:
    registry = WorkerRegistry(InMemoryWorkerStore())
    worker = registry.register(make_registration())

    with pytest.raises(ValidationError):
        worker.display_name = "changed"  # type: ignore[misc]
