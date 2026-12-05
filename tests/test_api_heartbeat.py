"""Tests for heartbeats, offline detection and status filtering."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from typing import Any

from fastapi import FastAPI
from fastapi.testclient import TestClient

WORKERS_URL = "/api/v1/workers"


def register(
    client: TestClient,
    payload: dict[str, Any],
) -> dict[str, Any]:
    response = client.post(WORKERS_URL, json=payload)
    assert response.status_code == 201
    return response.json()


def test_heartbeat_updates_last_seen_and_keeps_worker_online(
    client: TestClient,
    registration_payload: dict[str, Any],
    fake_clock: Any,
) -> None:
    created = register(client, registration_payload)
    fake_clock.advance(3)

    response = client.post(f"{WORKERS_URL}/pc1-sim-01/heartbeat")

    assert response.status_code == 200
    worker = response.json()
    assert worker["status"] == "online"
    assert worker["registered_at"] == created["registered_at"]
    assert datetime.fromisoformat(worker["last_seen_at"]) == fake_clock.now()
    assert worker["last_seen_at"] != created["last_seen_at"]
    assert worker["simulated"] is True


def test_heartbeat_requires_authentication_before_resolving_worker(
    client: TestClient,
) -> None:
    response = client.post(f"{WORKERS_URL}/missing/heartbeat")

    assert response.status_code == 401
    assert response.json() == {"detail": "Authentication required"}


def test_worker_stays_online_before_timeout_and_goes_offline_after(
    client: TestClient,
    app: FastAPI,
    registration_payload: dict[str, Any],
    fake_clock: Any,
) -> None:
    register(client, registration_payload)
    registry = app.state.registry

    fake_clock.advance(14)
    assert registry.mark_stale_workers_offline() == []

    fake_clock.advance(2)  # 16 seconds since the last heartbeat
    offline = registry.mark_stale_workers_offline()

    assert [worker.worker_id for worker in offline] == ["pc1-sim-01"]
    assert client.get(f"{WORKERS_URL}/pc1-sim-01").json()["status"] == "offline"


def test_heartbeat_revives_an_offline_worker(
    client: TestClient,
    app: FastAPI,
    registration_payload: dict[str, Any],
    fake_clock: Any,
) -> None:
    register(client, registration_payload)
    registry = app.state.registry

    fake_clock.advance(16)
    registry.mark_stale_workers_offline()
    assert client.get(f"{WORKERS_URL}/pc1-sim-01").json()["status"] == "offline"

    fake_clock.advance(2)
    response = client.post(f"{WORKERS_URL}/pc1-sim-01/heartbeat")

    assert response.status_code == 200
    recovered = response.json()
    assert recovered["status"] == "online"
    assert datetime.fromisoformat(recovered["last_seen_at"]) == fake_clock.now()

    # The refreshed timestamp protects the worker from an immediate sweep.
    assert registry.mark_stale_workers_offline() == []


def test_status_filter_returns_only_matching_workers(
    client: TestClient,
    app: FastAPI,
    registration_payload: dict[str, Any],
    fake_clock: Any,
) -> None:
    register(client, registration_payload)  # last seen at t=0
    fake_clock.advance(10)

    second = {
        **registration_payload,
        "worker_id": "pc1-sim-02",
        "display_name": "Second simulated worker",
        "simulated": False,
    }
    register(client, second)  # last seen at t=10

    fake_clock.advance(6)  # first worker is 16s stale, second is 6s fresh
    app.state.registry.mark_stale_workers_offline()

    all_workers = client.get(WORKERS_URL).json()
    assert [(w["worker_id"], w["status"]) for w in all_workers] == [
        ("pc1-sim-01", "offline"),
        ("pc1-sim-02", "online"),
    ]

    online = client.get(WORKERS_URL, params={"status": "online"}).json()
    offline = client.get(WORKERS_URL, params={"status": "offline"}).json()

    assert [w["worker_id"] for w in online] == ["pc1-sim-02"]
    assert online[0]["simulated"] is False
    assert [w["worker_id"] for w in offline] == ["pc1-sim-01"]
    assert offline[0]["simulated"] is True
    assert client.get(WORKERS_URL, params={"status": "unknown"}).status_code == 422


def test_concurrent_heartbeats_and_sweeps_leave_worker_online(
    client: TestClient,
    app: FastAPI,
    registration_payload: dict[str, Any],
    fake_clock: Any,
) -> None:
    """A heartbeat must never be lost to a concurrently running sweep."""
    register(client, registration_payload)
    registry = app.state.registry
    fake_clock.advance(20)  # worker is stale before the race starts

    def heartbeat() -> object:
        return registry.heartbeat("pc1-sim-01")

    def sweep() -> object:
        return registry.mark_stale_workers_offline()

    with ThreadPoolExecutor(max_workers=16) as executor:
        futures = [executor.submit(heartbeat) for _ in range(40)]
        futures += [executor.submit(sweep) for _ in range(40)]
        for future in futures:
            future.result()

    worker = registry.get("pc1-sim-01")
    assert worker is not None
    assert worker.status.value == "online"
    assert worker.last_seen_at == fake_clock.now()
