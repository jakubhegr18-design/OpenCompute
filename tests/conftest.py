"""Shared pytest fixtures for the OpenCompute test suite."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from opencompute.coordinator.main import create_app


@pytest.fixture
def client() -> Iterator[TestClient]:
    """A fresh Coordinator with an isolated in-memory store for each test."""
    with TestClient(create_app()) as test_client:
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
