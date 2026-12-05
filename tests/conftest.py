"""Shared pytest fixtures for the OpenCompute test suite."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import datetime, timedelta, timezone
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from opencompute.coordinator.config import Settings
from opencompute.coordinator.main import create_app
from opencompute.coordinator.store import InMemoryWorkerStore


class FakeClock:
    """A clock that only moves when a test tells it to."""

    def __init__(self, start: datetime) -> None:
        self._now = start

    def now(self) -> datetime:
        return self._now

    def advance(self, seconds: float) -> None:
        self._now += timedelta(seconds=seconds)


@pytest.fixture
def fake_clock() -> FakeClock:
    """Deterministic clock used by the API and monitor tests."""
    return FakeClock(datetime(2026, 1, 1, 12, 0, 0, tzinfo=timezone.utc))


@pytest.fixture
def app(fake_clock: FakeClock) -> FastAPI:
    """A Coordinator with a fake clock and the background monitor disabled.

    Tests trigger offline sweeps explicitly, so no test sleeps or depends on
    real wall-clock timing.
    """
    settings = Settings(
        heartbeat_timeout_seconds=15.0,
        monitor_interval_seconds=5.0,
        monitor_enabled=False,
    )
    return create_app(
        store=InMemoryWorkerStore(), settings=settings, clock=fake_clock
    )


@pytest.fixture
def client(app: FastAPI) -> Iterator[TestClient]:
    """A test client bound to the per-test Coordinator."""
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def registration_payload() -> dict[str, Any]:
    """A valid registration body; each test receives its own copy."""
    return {
        "worker_id": "pc1-sim-01",
        "display_name": "Simulated RTX 4060 worker",
        "simulated": True,
        "hardware": {
            "cpu_model": "AMD Ryzen 5 5600 6-Core Processor",
            "physical_cores": 6,
            "logical_cores": 12,
            "total_ram_mb": 16384,
            "gpu_model": "NVIDIA GeForce RTX 4060",
            "vram_mb": 8188,
        },
        "tags": ["gpu", "local"],
        "agent_version": "0.1.0",
    }
