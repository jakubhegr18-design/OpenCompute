"""Request-layer protections for the Coordinator."""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient

from opencompute.coordinator.request_security import SlidingWindowLimiter


def _client(app: FastAPI, *, peer: str = "127.0.0.1") -> TestClient:
    return TestClient(
        app,
        base_url="http://127.0.0.1",
        client=(peer, 50000),
    )


def test_rejects_host_outside_allowlist(app: FastAPI) -> None:
    with _client(app) as client:
        response = client.get("/health", headers={"Host": "attacker.example"})

    assert response.status_code == 400
    assert response.json() == {"detail": "Invalid Host header"}


def test_rejects_plain_http_from_non_loopback_peer(app: FastAPI) -> None:
    with _client(app, peer="192.0.2.10") as client:
        response = client.get("/health")

    assert response.status_code == 400
    assert "loopback" in response.json()["detail"]


def test_does_not_trust_forwarded_scheme_headers(app: FastAPI) -> None:
    client = TestClient(
        app,
        base_url="https://127.0.0.1",
        client=("127.0.0.1", 50000),
    )
    with client:
        response = client.get("/health", headers={"X-Forwarded-Proto": "https"})

    assert response.status_code == 400


def test_rejects_request_body_over_configured_limit(app: FastAPI) -> None:
    with _client(app) as client:
        response = client.post(
            "/api/v1/workers",
            content=b"x" * (1_048_576 + 1),
            headers={"Authorization": "Bearer oc_enroll_" + "a" * 43},
        )

    assert response.status_code == 413


def test_api_documentation_is_disabled_by_default(app: FastAPI) -> None:
    with _client(app) as client:
        assert client.get("/docs").status_code == 404
        assert client.get("/redoc").status_code == 404
        assert client.get("/openapi.json").status_code == 404


def test_dashboard_is_available_without_embedding_a_credential(app: FastAPI) -> None:
    with _client(app) as client:
        response = client.get("/dashboard")

    assert response.status_code == 200
    assert "Admin credential" in response.text
    assert app.state.test_admin_credential not in response.text


def test_sliding_window_limiter_bounds_calls_and_recovers() -> None:
    limiter = SlidingWindowLimiter()
    assert limiter.check("test", "peer", limit=2, window_seconds=10, now=0) is None
    assert limiter.check("test", "peer", limit=2, window_seconds=10, now=1) is None
    wait, first_block = limiter.check_with_state(
        "test", "peer", limit=2, window_seconds=10, now=2
    )
    assert wait == 8
    assert first_block is True
    _wait, first_block = limiter.check_with_state(
        "test", "peer", limit=2, window_seconds=10, now=3
    )
    assert first_block is False
    assert limiter.check("test", "peer", limit=2, window_seconds=10, now=11) is None
