"""Shared pytest fixtures for the OpenCompute test suite."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import urlsplit

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from opencompute.coordinator.config import Settings
from opencompute.coordinator.main import create_app
from opencompute.coordinator.store import InMemoryWorkerStore
from opencompute.coordinator.security import TokenType, create_token, hash_token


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
    store = InMemoryWorkerStore()
    admin_credential = create_token(TokenType.ADMIN)
    store.create_admin_credential(hash_token(admin_credential), fake_clock.now())
    app = create_app(store=store, settings=settings, clock=fake_clock)
    app.state.test_admin_credential = admin_credential
    return app


@pytest.fixture
def client(app: FastAPI) -> Iterator[TestClient]:
    """A test client bound to the per-test Coordinator."""
    with AuthenticatedTestClient(
        app, base_url="http://127.0.0.1", client=("127.0.0.1", 50000)
    ) as test_client:
        yield test_client


class AuthenticatedTestClient(TestClient):
    """Keep legacy endpoint tests focused while issuing real test credentials."""

    def request(self, method: str, url: str, *args: Any, **kwargs: Any):
        parts = urlsplit(url)
        path = parts.path or url
        headers = dict(kwargs.pop("headers", {}) or {})
        admin = self.app.state.test_admin_credential
        worker_id: str | None = None

        if method.upper() == "POST" and path == "/api/v1/workers":
            body = kwargs.get("json")
            worker_id = body.get("worker_id") if isinstance(body, dict) else None
            if worker_id is not None and "authorization" not in {
                key.lower() for key in headers
            }:
                enrollment = super().request(
                    "POST",
                    "/api/v1/admin/enrollments",
                    json={"worker_id": worker_id},
                    headers={"Authorization": f"Bearer {admin}"},
                )
                if enrollment.status_code == 200:
                    token = enrollment.json()["enrollment_token"]
                    headers["Authorization"] = f"Bearer {token}"
        elif method.upper() == "POST" and path.endswith("/heartbeat"):
            worker_id = path.split("/")[-2]
            token = getattr(self, "worker_credentials", {}).get(worker_id)
            if token:
                headers["Authorization"] = f"Bearer {token}"
        elif (
            path == "/api/v1/workers/route"
            or path == "/api/v1/workers"
            or (path.startswith("/api/v1/workers/") and not path.endswith("/heartbeat"))
            or path.startswith("/api/v1/admin/")
        ):
            headers.setdefault("Authorization", f"Bearer {admin}")

        response = super().request(method, url, *args, headers=headers, **kwargs)
        if (
            method.upper() == "POST"
            and path == "/api/v1/workers"
            and response.status_code == 201
        ):
            body = response.json()
            credentials = getattr(self, "worker_credentials", {})
            credentials[body["worker_id"]] = body["worker_credential"]
            self.worker_credentials = credentials
        return response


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
