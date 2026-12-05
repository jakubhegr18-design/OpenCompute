"""Coordinator API behavior across SQLite-backed restarts."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from opencompute.coordinator.config import Settings
from opencompute.coordinator.main import create_app
from opencompute.coordinator.security import TokenType, create_token, hash_token
from opencompute.coordinator.sqlite_store import SQLiteWorkerStore
import opencompute.coordinator.sqlite_store as sqlite_store_module


@pytest.fixture(autouse=True)
def use_test_directory_permissions(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep API persistence tests focused on SQLite, not host ACL provisioning."""
    monkeypatch.setattr(
        sqlite_store_module,
        "secure_database_directory",
        lambda directory, database_path: None,
    )
    monkeypatch.setattr(sqlite_store_module, "secure_database_file", lambda path: None)


def test_registration_and_metrics_survive_restart_and_start_offline(
    tmp_path: Path,
    registration_payload: dict[str, Any],
) -> None:
    db_path = tmp_path / "coordinator.sqlite3"
    settings = Settings(database_path=db_path, monitor_enabled=False)
    admin_credential = create_token(TokenType.ADMIN)
    bootstrap = SQLiteWorkerStore(db_path)
    bootstrap.initialize()
    assert bootstrap.create_admin_credential(
        hash_token(admin_credential), datetime.now(timezone.utc)
    )
    bootstrap.close()
    app = create_app(settings=settings)
    with TestClient(
        app, base_url="http://127.0.0.1", client=("127.0.0.1", 50000)
    ) as client:
        admin_headers = {"Authorization": f"Bearer {admin_credential}"}
        enrollment = client.post(
            "/api/v1/admin/enrollments",
            json={"worker_id": "pc1-sim-01"},
            headers=admin_headers,
        )
        enrollment_token = enrollment.json()["enrollment_token"]
        response = client.post(
            "/api/v1/workers",
            json=registration_payload,
            headers={"Authorization": f"Bearer {enrollment_token}"},
        )
        assert response.status_code == 201
        worker_credential = response.json()["worker_credential"]
        heartbeat = client.post(
            "/api/v1/workers/pc1-sim-01/heartbeat",
            json={
                "metrics": {
                    "cpu_percent": 72.5,
                    "sampled_at": "2026-01-01T10:00:00+02:00",
                }
            },
            headers={"Authorization": f"Bearer {worker_credential}"},
        )
        assert heartbeat.status_code == 200
        assert heartbeat.json()["metrics"]["sampled_at"] == "2026-01-01T08:00:00Z"

    restarted = create_app(settings=settings)
    with TestClient(
        restarted, base_url="http://127.0.0.1", client=("127.0.0.1", 50000)
    ) as client:
        admin_headers = {"Authorization": f"Bearer {admin_credential}"}
        persisted = client.get("/api/v1/workers/pc1-sim-01", headers=admin_headers)
        assert persisted.status_code == 200
        assert persisted.json()["status"] == "offline"
        assert persisted.json()["metrics"]["cpu_percent"] == 72.5
        audit = client.get("/api/v1/admin/audit", headers=admin_headers)
        assert any(
            event["event_type"] == "worker_offline"
            and event["reason_code"] == "coordinator_restart"
            for event in audit.json()
        )

        revived = client.post(
            "/api/v1/workers/pc1-sim-01/heartbeat",
            headers={"Authorization": f"Bearer {worker_credential}"},
        )
        assert revived.status_code == 200
        assert revived.json()["status"] == "online"
        assert revived.json()["metrics"]["cpu_percent"] == 72.5
        audit = client.get("/api/v1/admin/audit", headers=admin_headers)
        assert any(event["event_type"] == "worker_online" for event in audit.json())


def test_second_app_cannot_open_database_while_first_is_running(
    tmp_path: Path,
) -> None:
    settings = Settings(
        database_path=tmp_path / "coordinator.sqlite3",
        monitor_enabled=False,
    )
    first = create_app(settings=settings)
    second = create_app(settings=settings)
    with TestClient(first, base_url="http://127.0.0.1", client=("127.0.0.1", 50000)):
        try:
            with TestClient(
                second, base_url="http://127.0.0.1", client=("127.0.0.1", 50000)
            ):
                raise AssertionError("second Coordinator unexpectedly started")
        except RuntimeError as exc:
            assert "already holds the database lock" in str(exc)
