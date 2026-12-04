"""End-to-end tests for the worker HTTP endpoints."""

from __future__ import annotations

from datetime import datetime
from typing import Any

import pytest
from fastapi.testclient import TestClient

WORKERS_URL = "/api/v1/workers"


def test_health(client: TestClient) -> None:
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_register_worker(
    client: TestClient,
    registration_payload: dict[str, Any],
) -> None:
    response = client.post(WORKERS_URL, json=registration_payload)

    assert response.status_code == 201
    body = response.json()
    assert response.headers["location"] == f"{WORKERS_URL}/pc1-sim-01"
    assert body["worker_id"] == "pc1-sim-01"
    assert body["simulated"] is True
    assert body["status"] == "online"
    assert body["hardware"]["vram_mb"] == 8188
    assert datetime.fromisoformat(body["registered_at"]) == datetime.fromisoformat(
        body["last_seen_at"]
    )


def test_register_duplicate_returns_conflict(
    client: TestClient,
    registration_payload: dict[str, Any],
) -> None:
    assert client.post(WORKERS_URL, json=registration_payload).status_code == 201

    response = client.post(WORKERS_URL, json=registration_payload)

    assert response.status_code == 409
    assert response.json() == {
        "detail": "Worker 'pc1-sim-01' is already registered"
    }


def test_list_workers_preserves_registration_order(
    client: TestClient,
    registration_payload: dict[str, Any],
) -> None:
    first = dict(registration_payload)
    second = {
        **registration_payload,
        "worker_id": "pc1-sim-02",
        "display_name": "Second simulated worker",
        "simulated": False,
        "hardware": {
            **registration_payload["hardware"],
            "physical_cores": 4,
            "logical_cores": 8,
        },
    }
    client.post(WORKERS_URL, json=first)
    client.post(WORKERS_URL, json=second)

    response = client.get(WORKERS_URL)

    assert response.status_code == 200
    workers = response.json()
    assert [worker["worker_id"] for worker in workers] == [
        "pc1-sim-01",
        "pc1-sim-02",
    ]
    assert [worker["simulated"] for worker in workers] == [True, False]


def test_get_worker_by_id(
    client: TestClient,
    registration_payload: dict[str, Any],
) -> None:
    client.post(WORKERS_URL, json=registration_payload)

    response = client.get(f"{WORKERS_URL}/pc1-sim-01")

    assert response.status_code == 200
    assert response.json()["display_name"] == "Simulated RTX 4060 worker"


def test_get_unknown_worker_returns_not_found(client: TestClient) -> None:
    response = client.get(f"{WORKERS_URL}/does-not-exist")

    assert response.status_code == 404
    assert response.json() == {
        "detail": "Worker 'does-not-exist' not found"
    }


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("worker_id", "INVALID ID"),
        ("worker_id", ""),
        ("display_name", ""),
        ("simulated", None),
        ("tags", ["UPPERCASE"]),
        ("unexpected_field", "not allowed"),
    ],
)
def test_register_rejects_invalid_payloads(
    client: TestClient,
    registration_payload: dict[str, Any],
    field: str,
    value: object,
) -> None:
    payload = dict(registration_payload)
    payload[field] = value

    response = client.post(WORKERS_URL, json=payload)

    assert response.status_code == 422


def test_register_rejects_inconsistent_hardware(
    client: TestClient,
    registration_payload: dict[str, Any],
) -> None:
    payload = dict(registration_payload)
    payload["hardware"] = {
        **registration_payload["hardware"],
        "physical_cores": 16,
        "logical_cores": 8,
    }

    response = client.post(WORKERS_URL, json=payload)

    assert response.status_code == 422


def test_register_requires_hardware(
    client: TestClient,
    registration_payload: dict[str, Any],
) -> None:
    payload = dict(registration_payload)
    payload.pop("hardware")

    response = client.post(WORKERS_URL, json=payload)

    assert response.status_code == 422
