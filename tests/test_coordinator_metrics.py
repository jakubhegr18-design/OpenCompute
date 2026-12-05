"""Tests for live worker metrics, limits and heartbeat bodies."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from opencompute.coordinator.models import (
    WorkerLimits,
    WorkerMetrics,
    WorkerRegistration,
)
from opencompute.coordinator.registry import WorkerRegistry
from opencompute.coordinator.store import InMemoryWorkerStore

WORKERS_URL = "/api/v1/workers"
NOW = datetime(2026, 1, 1, 12, 0, 0, tzinfo=timezone.utc)


def make_metrics(**overrides: object) -> WorkerMetrics:
    values: dict[str, object] = {"sampled_at": NOW}
    values.update(overrides)
    return WorkerMetrics(**values)


def make_registration(
    worker_id: str = "metrics-worker",
    *,
    limits: WorkerLimits | None = None,
) -> WorkerRegistration:
    return WorkerRegistration(
        worker_id=worker_id,
        display_name="Metrics worker",
        simulated=False,
        hardware={
            "cpu_model": "Test CPU",
            "physical_cores": 4,
            "logical_cores": 8,
            "total_ram_mb": 16384,
        },
        limits=limits or WorkerLimits(),
    )


def test_metrics_reject_out_of_range_percentages() -> None:
    with pytest.raises(ValidationError):
        make_metrics(cpu_percent=-1)
    with pytest.raises(ValidationError):
        make_metrics(memory_percent=100.1)


def test_metrics_reject_unknown_fields() -> None:
    with pytest.raises(ValidationError):
        make_metrics(temperature_c=80)


def test_missing_measurements_are_ignored_by_limits() -> None:
    limits = WorkerLimits(
        max_cpu_percent=10,
        max_memory_percent=10,
        max_gpu_percent=10,
        max_vram_percent=10,
    )

    assert limits.allows(make_metrics()) is True


def test_limits_detect_each_overloaded_resource() -> None:
    limits = WorkerLimits(
        max_cpu_percent=50,
        max_memory_percent=50,
        max_gpu_percent=50,
        max_vram_percent=50,
    )

    assert limits.allows(make_metrics(cpu_percent=50)) is True
    assert limits.allows(make_metrics(cpu_percent=50.1)) is False
    assert limits.allows(make_metrics(memory_percent=51)) is False
    assert limits.allows(make_metrics(gpu_utilization_percent=51)) is False
    assert limits.allows(make_metrics(vram_percent=51)) is False


def test_registry_stores_metrics_and_marks_worker_limited() -> None:
    registry = WorkerRegistry(InMemoryWorkerStore())
    registry.register(make_registration())
    metrics = make_metrics(cpu_percent=80, memory_percent=40)

    worker = registry.heartbeat("metrics-worker", now=NOW, metrics=metrics)

    assert worker is not None
    assert worker.metrics == metrics
    assert worker.accepting_tasks is True


def test_registry_marks_worker_limited_when_a_limit_is_exceeded() -> None:
    registry = WorkerRegistry(InMemoryWorkerStore())
    registry.register(make_registration(limits=WorkerLimits(max_memory_percent=50)))

    worker = registry.heartbeat(
        "metrics-worker",
        now=NOW,
        metrics=make_metrics(memory_percent=75),
    )

    assert worker is not None
    assert worker.accepting_tasks is False


def test_heartbeat_without_metrics_keeps_the_previous_sample() -> None:
    registry = WorkerRegistry(InMemoryWorkerStore())
    registry.register(make_registration(limits=WorkerLimits(max_cpu_percent=50)))
    limited = make_metrics(cpu_percent=90)
    registry.heartbeat("metrics-worker", now=NOW, metrics=limited)

    worker = registry.heartbeat(
        "metrics-worker",
        now=datetime(2026, 1, 1, 12, 0, 5, tzinfo=timezone.utc),
    )

    assert worker is not None
    assert worker.metrics == limited
    assert worker.accepting_tasks is False


def test_registration_carries_limits(
    client: TestClient,
    registration_payload: dict[str, Any],
) -> None:
    payload = {
        **registration_payload,
        "limits": {"max_cpu_percent": 60, "max_memory_percent": 70},
    }

    response = client.post(WORKERS_URL, json=payload)

    assert response.status_code == 201
    limits = response.json()["limits"]
    assert limits["max_cpu_percent"] == 60.0
    assert limits["max_memory_percent"] == 70.0
    assert limits["max_gpu_percent"] == 90.0
    assert limits["max_vram_percent"] == 90.0


def test_registration_rejects_invalid_limits(
    client: TestClient,
    registration_payload: dict[str, Any],
) -> None:
    payload = {
        **registration_payload,
        "limits": {"max_cpu_percent": 0},
    }

    assert client.post(WORKERS_URL, json=payload).status_code == 422


def test_heartbeat_accepts_metrics_body(
    client: TestClient,
    registration_payload: dict[str, Any],
) -> None:
    assert client.post(WORKERS_URL, json=registration_payload).status_code == 201

    response = client.post(
        f"{WORKERS_URL}/pc1-sim-01/heartbeat",
        json={
            "metrics": {
                "cpu_percent": 96,
                "memory_percent": 40,
                "memory_used_mb": 6500,
                "gpu_utilization_percent": 12,
                "vram_percent": 20,
                "vram_used_mb": 1600,
                "sampled_at": NOW.isoformat(),
            }
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["metrics"]["cpu_percent"] == 96.0
    assert body["metrics"]["memory_used_mb"] == 6500
    assert (
        datetime.fromisoformat(body["metrics"]["sampled_at"].replace("Z", "+00:00"))
        == NOW
    )
    assert body["accepting_tasks"] is False


def test_heartbeat_recovers_accepting_state_on_a_new_sample(
    client: TestClient,
    registration_payload: dict[str, Any],
) -> None:
    assert client.post(WORKERS_URL, json=registration_payload).status_code == 201
    heartbeat_url = f"{WORKERS_URL}/pc1-sim-01/heartbeat"

    limited = client.post(
        heartbeat_url,
        json={"metrics": {"cpu_percent": 96, "sampled_at": NOW.isoformat()}},
    )
    assert limited.json()["accepting_tasks"] is False

    recovered = client.post(
        heartbeat_url,
        json={"metrics": {"cpu_percent": 5, "sampled_at": NOW.isoformat()}},
    )
    assert recovered.json()["accepting_tasks"] is True


def test_heartbeat_rejects_invalid_metrics(
    client: TestClient,
    registration_payload: dict[str, Any],
) -> None:
    assert client.post(WORKERS_URL, json=registration_payload).status_code == 201

    response = client.post(
        f"{WORKERS_URL}/pc1-sim-01/heartbeat",
        json={"metrics": {"cpu_percent": 150, "sampled_at": NOW.isoformat()}},
    )

    assert response.status_code == 422


def test_heartbeat_without_a_body_still_works(
    client: TestClient,
    registration_payload: dict[str, Any],
) -> None:
    assert client.post(WORKERS_URL, json=registration_payload).status_code == 201

    response = client.post(f"{WORKERS_URL}/pc1-sim-01/heartbeat")

    assert response.status_code == 200
    assert response.json()["metrics"] is None
    assert response.json()["accepting_tasks"] is True
