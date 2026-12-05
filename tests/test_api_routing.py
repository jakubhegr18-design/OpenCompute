"""HTTP tests for the advisory worker routing endpoint."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from fastapi.testclient import TestClient


def test_route_recommends_low_load_worker_without_changing_registry(
    client: TestClient,
    registration_payload: dict[str, Any],
) -> None:
    first = client.post("/api/v1/workers", json=registration_payload)
    assert first.status_code == 201
    second_payload = {
        **registration_payload,
        "worker_id": "pc1-sim-02",
        "display_name": "Second simulated worker",
    }
    assert client.post("/api/v1/workers", json=second_payload).status_code == 201

    sampled_at = datetime.now(timezone.utc).isoformat()
    for worker_id, cpu_load in (("pc1-sim-01", 20), ("pc1-sim-02", 60)):
        heartbeat = client.post(
            f"/api/v1/workers/{worker_id}/heartbeat",
            json={
                "metrics": {
                    "cpu_percent": cpu_load,
                    "memory_used_mb": 2_000,
                    "vram_used_mb": 1_000,
                    "sampled_at": sampled_at,
                }
            },
        )
        assert heartbeat.status_code == 200

    before = client.get("/api/v1/workers").json()
    response = client.post(
        "/api/v1/workers/route",
        json={
            "min_cpu_cores": 4,
            "min_ram_mb": 5_000,
            "min_vram_mb": 2_000,
            "required_tags": ["gpu"],
        },
    )

    assert response.status_code == 200
    result = response.json()
    assert result["advisory"] is True
    assert result["recommended_worker_id"] == "pc1-sim-01"
    assert [item["worker_id"] for item in result["candidates"]] == [
        "pc1-sim-01",
        "pc1-sim-02",
    ]
    assert client.get("/api/v1/workers").json() == before


def test_route_returns_no_recommendation_when_nothing_fits(
    client: TestClient,
    registration_payload: dict[str, Any],
) -> None:
    assert client.post("/api/v1/workers", json=registration_payload).status_code == 201

    response = client.post(
        "/api/v1/workers/route",
        json={"min_cpu_cores": 999},
    )

    assert response.status_code == 200
    assert response.json()["recommended_worker_id"] is None
    assert response.json()["candidates"] == []
    assert response.json()["excluded"][0]["worker_id"] == "pc1-sim-01"


def test_route_rejects_unknown_requirement_fields(
    client: TestClient,
) -> None:
    response = client.post(
        "/api/v1/workers/route",
        json={"run_command": "echo unsafe"},
    )

    assert response.status_code == 422
