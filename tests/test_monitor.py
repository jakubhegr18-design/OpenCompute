"""Tests for the offline monitor lifecycle and configuration."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient

from opencompute.coordinator.config import Settings
from opencompute.coordinator.main import create_app
from opencompute.coordinator.models import HardwareInfo, WorkerRegistration
from opencompute.coordinator.monitor import OfflineMonitor
from opencompute.coordinator.registry import WorkerRegistry
from opencompute.coordinator.store import InMemoryWorkerStore


def make_registration() -> WorkerRegistration:
    return WorkerRegistration(
        worker_id="sim-01",
        display_name="Test worker",
        simulated=True,
        hardware=HardwareInfo(
            cpu_model="Test CPU",
            physical_cores=4,
            logical_cores=8,
            total_ram_mb=8192,
        ),
    )


def test_sweep_once_marks_stale_workers_and_is_idempotent(
    fake_clock: Any,
) -> None:
    registry = WorkerRegistry(
        InMemoryWorkerStore(),
        clock=fake_clock,
        heartbeat_timeout=timedelta(seconds=15),
    )
    registry.register(make_registration())
    monitor = OfflineMonitor(registry, interval_seconds=60)

    fake_clock.advance(16)
    offline = monitor.sweep_once()

    assert [worker.worker_id for worker in offline] == ["sim-01"]
    assert offline[0].status.value == "offline"
    # A second sweep must not re-report an already-offline worker.
    assert monitor.sweep_once() == []


@pytest.mark.asyncio
async def test_start_is_idempotent_and_stop_is_clean() -> None:
    registry = WorkerRegistry(InMemoryWorkerStore())
    monitor = OfflineMonitor(registry, interval_seconds=60)

    assert monitor.is_running is False

    first_task = monitor.start()
    second_task = monitor.start()

    assert first_task is second_task
    assert monitor.is_running is True

    await monitor.stop()
    assert monitor.is_running is False

    # Stopping twice must not raise.
    await monitor.stop()
    assert monitor.is_running is False


def test_app_lifespan_starts_and_stops_the_monitor() -> None:
    app = create_app(
        settings=Settings(
            heartbeat_timeout_seconds=15.0,
            monitor_interval_seconds=60.0,
            monitor_enabled=True,
        ),
        store=InMemoryWorkerStore(),
    )
    monitor = app.state.monitor

    assert monitor.is_running is False
    with TestClient(
        app, base_url="http://127.0.0.1", client=("127.0.0.1", 50000)
    ) as client:
        assert monitor.is_running is True
        assert client.get("/health").status_code == 200
    assert monitor.is_running is False


def test_monitor_can_be_disabled() -> None:
    app = create_app(
        settings=Settings(
            heartbeat_timeout_seconds=15.0,
            monitor_interval_seconds=60.0,
            monitor_enabled=False,
        ),
        store=InMemoryWorkerStore(),
    )

    with TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 50000)):
        assert app.state.monitor.is_running is False


def test_settings_read_environment_overrides(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENCOMPUTE_HEARTBEAT_TIMEOUT_SECONDS", "3")
    monkeypatch.setenv("OPENCOMPUTE_MONITOR_INTERVAL_SECONDS", "0.5")
    monkeypatch.setenv("OPENCOMPUTE_MONITOR_ENABLED", "false")

    settings = Settings()

    assert settings.heartbeat_timeout_seconds == 3
    assert settings.monitor_interval_seconds == 0.5
    assert settings.monitor_enabled is False
