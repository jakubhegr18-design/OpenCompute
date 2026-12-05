"""Tests for the Coordinator HTTP client used by the Worker Agent."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

import httpx
import pytest

from opencompute.agent.client import (
    CoordinatorClient,
    CoordinatorProtocolError,
    CoordinatorResponseError,
    CoordinatorUnavailableError,
)
from opencompute.agent.config import AgentSettings
from opencompute.agent.mapping import build_registration
from opencompute.coordinator.models import WorkerMetrics, WorkerRegistration
from opencompute.hardware.models import CpuInfo, HardwareInfo, MemoryInfo

NOW = datetime(2026, 1, 1, 12, 0, 0, tzinfo=timezone.utc)


def worker_payload() -> dict[str, Any]:
    return {
        "worker_id": "test-worker",
        "display_name": "Test worker",
        "simulated": False,
        "hardware": {
            "cpu_model": "Test CPU",
            "physical_cores": 4,
            "logical_cores": 8,
            "total_ram_mb": 16384,
            "gpu_model": None,
            "vram_mb": None,
        },
        "tags": [],
        "agent_version": "0.1.0",
        "status": "online",
        "registered_at": "2026-01-01T00:00:00Z",
        "last_seen_at": "2026-01-01T00:00:00Z",
    }


def make_registration() -> WorkerRegistration:
    return build_registration(
        HardwareInfo(
            cpu=CpuInfo(model="Test CPU", physical_cores=4, logical_cores=8),
            memory=MemoryInfo(total_mb=16384),
        ),
        AgentSettings(_env_file=None, worker_id="test-worker"),
    )


def make_client(
    handler: Any,
) -> tuple[CoordinatorClient, httpx.Client]:
    http_client = httpx.Client(transport=httpx.MockTransport(handler))
    return (
        CoordinatorClient("http://coordinator:8000", http_client=http_client),
        http_client,
    )


def test_register_posts_the_registration() -> None:
    seen: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["method"] = request.method
        seen["path"] = request.url.path
        seen["body"] = json.loads(request.content)
        return httpx.Response(201, json=worker_payload())

    client, http_client = make_client(handler)
    try:
        worker = client.register(make_registration())
    finally:
        http_client.close()

    assert seen["method"] == "POST"
    assert seen["path"] == "/api/v1/workers"
    assert seen["body"]["worker_id"] == "test-worker"
    assert worker.worker_id == "test-worker"
    assert worker.status.value == "online"


def test_heartbeat_posts_to_the_worker_path() -> None:
    seen: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["method"] = request.method
        seen["path"] = request.url.path
        return httpx.Response(200, json=worker_payload())

    client, http_client = make_client(handler)
    try:
        worker = client.heartbeat("test-worker")
    finally:
        http_client.close()

    assert seen["method"] == "POST"
    assert seen["path"] == "/api/v1/workers/test-worker/heartbeat"
    assert worker.worker_id == "test-worker"


def test_heartbeat_sends_metrics_as_the_body() -> None:
    seen: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json=worker_payload())

    client, http_client = make_client(handler)
    metrics = WorkerMetrics(
        cpu_percent=42.5,
        memory_percent=61.2,
        memory_used_mb=9950,
        gpu_utilization_percent=7.0,
        vram_percent=14.8,
        vram_used_mb=1210,
        sampled_at=NOW,
    )
    try:
        client.heartbeat("test-worker", metrics)
    finally:
        http_client.close()

    assert seen["body"] == {
        "metrics": {
            "cpu_percent": 42.5,
            "memory_percent": 61.2,
            "memory_used_mb": 9950,
            "gpu_utilization_percent": 7.0,
            "vram_percent": 14.8,
            "vram_used_mb": 1210,
            "sampled_at": "2026-01-01T12:00:00Z",
        }
    }


def test_heartbeat_without_metrics_sends_no_body() -> None:
    seen: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["content"] = request.content
        return httpx.Response(200, json=worker_payload())

    client, http_client = make_client(handler)
    try:
        client.heartbeat("test-worker")
    finally:
        http_client.close()

    assert seen["content"] == b""


def test_conflict_raises_response_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(409, json={"detail": "already registered"})

    client, http_client = make_client(handler)
    try:
        with pytest.raises(CoordinatorResponseError) as exc_info:
            client.register(make_registration())
    finally:
        http_client.close()

    assert exc_info.value.status_code == 409
    assert exc_info.value.detail == "already registered"


def test_missing_worker_raises_response_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(404, json={"detail": "not found"})

    client, http_client = make_client(handler)
    try:
        with pytest.raises(CoordinatorResponseError) as exc_info:
            client.heartbeat("unknown")
    finally:
        http_client.close()

    assert exc_info.value.status_code == 404


def test_server_error_raises_response_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, text="internal error")

    client, http_client = make_client(handler)
    try:
        with pytest.raises(CoordinatorResponseError) as exc_info:
            client.heartbeat("test-worker")
    finally:
        http_client.close()

    assert exc_info.value.status_code == 500
    assert "internal error" in exc_info.value.detail


def test_network_failure_raises_unavailable() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    client, http_client = make_client(handler)
    try:
        with pytest.raises(CoordinatorUnavailableError):
            client.heartbeat("test-worker")
    finally:
        http_client.close()


def test_invalid_json_raises_protocol_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="not json")

    client, http_client = make_client(handler)
    try:
        with pytest.raises(CoordinatorProtocolError):
            client.heartbeat("test-worker")
    finally:
        http_client.close()


def test_unexpected_worker_shape_raises_protocol_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"unexpected": True})

    client, http_client = make_client(handler)
    try:
        with pytest.raises(CoordinatorProtocolError):
            client.heartbeat("test-worker")
    finally:
        http_client.close()


def test_context_manager_closes_owned_client() -> None:
    with CoordinatorClient("http://coordinator:8000") as client:
        assert client._owns_client is True
