"""Authorization, enrollment, and revocation tests for the Coordinator API."""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI
from fastapi.testclient import TestClient


def _admin_headers(app: FastAPI) -> dict[str, str]:
    return {"Authorization": f"Bearer {app.state.test_admin_credential}"}


def test_sensitive_worker_endpoints_reject_missing_credentials(app: FastAPI) -> None:
    with TestClient(
        app, base_url="http://127.0.0.1", client=("127.0.0.1", 50000)
    ) as client:
        assert client.get("/api/v1/workers").status_code == 401
        assert client.post("/api/v1/workers", json={}).status_code == 422
        heartbeat = client.post("/api/v1/workers/missing/heartbeat")
        assert heartbeat.status_code == 401
        assert heartbeat.json() == {"detail": "Authentication required"}


def test_enrollment_is_bound_single_use_and_worker_credential_is_scoped(
    app: FastAPI,
    registration_payload: dict[str, Any],
) -> None:
    with TestClient(
        app, base_url="http://127.0.0.1", client=("127.0.0.1", 50000)
    ) as client:
        admin = _admin_headers(app)
        issued = client.post(
            "/api/v1/admin/enrollments",
            json={"worker_id": "pc1-sim-01"},
            headers=admin,
        )
        assert issued.status_code == 200
        enrollment = issued.json()["enrollment_token"]

        wrong_identity = {
            **registration_payload,
            "worker_id": "pc1-sim-02",
        }
        rejected = client.post(
            "/api/v1/workers",
            json=wrong_identity,
            headers={"Authorization": f"Bearer {enrollment}"},
        )
        assert rejected.status_code == 401

        enrolled = client.post(
            "/api/v1/workers",
            json=registration_payload,
            headers={"Authorization": f"Bearer {enrollment}"},
        )
        assert enrolled.status_code == 201
        assert enrolled.headers["cache-control"] == "no-store"
        worker_credential = enrolled.json()["worker_credential"]
        assert worker_credential.startswith("oc_worker_")
        assert (
            "worker_credential"
            not in client.get("/api/v1/workers/pc1-sim-01", headers=admin).json()
        )

        replay = client.post(
            "/api/v1/workers",
            json=registration_payload,
            headers={"Authorization": f"Bearer {enrollment}"},
        )
        assert replay.status_code == 401

        wrong_worker = client.post(
            "/api/v1/workers/pc1-sim-02/heartbeat",
            headers={"Authorization": f"Bearer {worker_credential}"},
        )
        assert wrong_worker.status_code == 401
        assert (
            client.get(
                "/api/v1/workers",
                headers={"Authorization": f"Bearer {worker_credential}"},
            ).status_code
            == 401
        )

        heartbeat = client.post(
            "/api/v1/workers/pc1-sim-01/heartbeat",
            headers={"Authorization": f"Bearer {worker_credential}"},
        )
        assert heartbeat.status_code == 200

        revoked = client.post("/api/v1/admin/workers/pc1-sim-01/revoke", headers=admin)
        assert revoked.status_code == 200
        stopped = client.post(
            "/api/v1/workers/pc1-sim-01/heartbeat",
            headers={"Authorization": f"Bearer {worker_credential}"},
        )
        assert stopped.status_code == 401


def test_admin_rotation_revokes_previous_token(app: FastAPI) -> None:
    old = _admin_headers(app)
    with TestClient(
        app, base_url="http://127.0.0.1", client=("127.0.0.1", 50000)
    ) as client:
        response = client.post("/api/v1/admin/credential/rotate", headers=old)
        assert response.status_code == 200
        assert response.headers["cache-control"] == "no-store"
        new_token = response.json()["admin_credential"]
        assert client.get("/api/v1/workers", headers=old).status_code == 401
        assert (
            client.get(
                "/api/v1/admin/audit",
                headers={"Authorization": f"Bearer {new_token}"},
            ).status_code
            == 200
        )


def test_enrollment_attempts_are_rate_limited_and_audited(
    app: FastAPI,
    registration_payload: dict[str, Any],
) -> None:
    with TestClient(
        app, base_url="http://127.0.0.1", client=("127.0.0.1", 50000)
    ) as client:
        for _ in range(5):
            denied = client.post(
                "/api/v1/workers",
                json=registration_payload,
                headers={"Authorization": "Bearer oc_enroll_" + "x" * 43},
            )
            assert denied.status_code == 401
        limited = client.post(
            "/api/v1/workers",
            json=registration_payload,
            headers={"Authorization": "Bearer oc_enroll_" + "x" * 43},
        )

    assert limited.status_code == 429
    assert int(limited.headers["retry-after"]) >= 1
    assert any(
        event["event_type"] == "rate_limit_triggered"
        for event in app.state.store.list_audit_events(20)
    )
