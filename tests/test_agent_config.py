"""Tests for Worker Agent configuration."""

from __future__ import annotations

import re

import pytest
from pydantic import ValidationError

from opencompute.agent.__main__ import main
from opencompute.agent.config import AgentSettings


def test_defaults_are_local_and_real() -> None:
    settings = AgentSettings(_env_file=None)

    assert settings.coordinator_url == "http://127.0.0.1:8000"
    assert re.fullmatch(r"worker-[0-9a-f]{12}", settings.worker_id)
    assert settings.simulated is False
    assert settings.tags == []
    assert settings.heartbeat_interval_seconds == 5.0
    assert settings.retry_interval_seconds == 5.0
    assert settings.request_timeout_seconds == 5.0


def test_environment_overrides(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENCOMPUTE_AGENT_COORDINATOR_URL", "http://192.0.2.10:9000/")
    monkeypatch.setenv("OPENCOMPUTE_AGENT_WORKER_ID", "lab-pc")
    monkeypatch.setenv("OPENCOMPUTE_AGENT_DISPLAY_NAME", "Lab PC")
    monkeypatch.setenv("OPENCOMPUTE_AGENT_SIMULATED", "true")
    monkeypatch.setenv("OPENCOMPUTE_AGENT_TAGS", '["gpu", "lab"]')
    monkeypatch.setenv("OPENCOMPUTE_AGENT_HEARTBEAT_INTERVAL_SECONDS", "2.5")

    settings = AgentSettings(_env_file=None)

    assert settings.coordinator_url == "http://192.0.2.10:9000"
    assert settings.worker_id == "lab-pc"
    assert settings.display_name == "Lab PC"
    assert settings.simulated is True
    assert settings.tags == ["gpu", "lab"]
    assert settings.heartbeat_interval_seconds == 2.5


def test_invalid_url_is_rejected() -> None:
    with pytest.raises(ValidationError):
        AgentSettings(_env_file=None, coordinator_url="192.0.2.10:9000")


def test_invalid_worker_id_is_rejected() -> None:
    with pytest.raises(ValidationError):
        AgentSettings(_env_file=None, worker_id="UPPER CASE")


def test_intervals_must_be_positive() -> None:
    with pytest.raises(ValidationError):
        AgentSettings(_env_file=None, heartbeat_interval_seconds=0)
    with pytest.raises(ValidationError):
        AgentSettings(_env_file=None, retry_interval_seconds=0)


def test_cli_rejects_malformed_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("OPENCOMPUTE_AGENT_TAGS", "not-json")

    assert main(["--once"]) == 2
