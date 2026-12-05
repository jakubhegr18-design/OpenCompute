"""Tests for Worker Agent configuration."""

from __future__ import annotations

import re

import pytest
from pydantic import ValidationError

from opencompute.agent.__main__ import _build_settings, _parse_args, main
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
    assert settings.monitor_enabled is True
    assert settings.max_cpu_percent == 90.0
    assert settings.max_memory_percent == 90.0
    assert settings.max_gpu_percent == 90.0
    assert settings.max_vram_percent == 90.0


def test_environment_overrides(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENCOMPUTE_AGENT_COORDINATOR_URL", "https://coordinator:9000/")
    monkeypatch.setenv("OPENCOMPUTE_AGENT_WORKER_ID", "lab-pc")
    monkeypatch.setenv("OPENCOMPUTE_AGENT_DISPLAY_NAME", "Lab PC")
    monkeypatch.setenv("OPENCOMPUTE_AGENT_SIMULATED", "true")
    monkeypatch.setenv("OPENCOMPUTE_AGENT_TAGS", '["gpu", "lab"]')
    monkeypatch.setenv("OPENCOMPUTE_AGENT_HEARTBEAT_INTERVAL_SECONDS", "2.5")

    settings = AgentSettings(_env_file=None)

    assert settings.coordinator_url == "https://coordinator:9000"
    assert settings.worker_id == "lab-pc"
    assert settings.display_name == "Lab PC"
    assert settings.simulated is True
    assert settings.tags == ["gpu", "lab"]
    assert settings.heartbeat_interval_seconds == 2.5


def test_monitoring_environment_overrides(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("OPENCOMPUTE_AGENT_MONITOR_ENABLED", "false")
    monkeypatch.setenv("OPENCOMPUTE_AGENT_MAX_CPU_PERCENT", "55")
    monkeypatch.setenv("OPENCOMPUTE_AGENT_MAX_MEMORY_PERCENT", "65")
    monkeypatch.setenv("OPENCOMPUTE_AGENT_MAX_GPU_PERCENT", "75")
    monkeypatch.setenv("OPENCOMPUTE_AGENT_MAX_VRAM_PERCENT", "85")

    settings = AgentSettings(_env_file=None)

    assert settings.monitor_enabled is False
    assert settings.max_cpu_percent == 55.0
    assert settings.max_memory_percent == 65.0
    assert settings.max_gpu_percent == 75.0
    assert settings.max_vram_percent == 85.0


@pytest.mark.parametrize(
    "field",
    [
        "max_cpu_percent",
        "max_memory_percent",
        "max_gpu_percent",
        "max_vram_percent",
    ],
)
@pytest.mark.parametrize("value", [0, -1, 100.1, 101])
def test_limits_must_be_within_the_valid_range(field: str, value: float) -> None:
    with pytest.raises(ValidationError):
        AgentSettings(_env_file=None, **{field: value})


def test_cli_monitoring_overrides_are_applied() -> None:
    args = _parse_args(
        [
            "--no-monitor",
            "--max-cpu-percent",
            "50",
            "--max-memory-percent",
            "60",
            "--max-gpu-percent",
            "70",
            "--max-vram-percent",
            "80",
        ]
    )

    settings = _build_settings(args)

    assert settings.monitor_enabled is False
    assert settings.max_cpu_percent == 50.0
    assert settings.max_memory_percent == 60.0
    assert settings.max_gpu_percent == 70.0
    assert settings.max_vram_percent == 80.0


def test_invalid_url_is_rejected() -> None:
    with pytest.raises(ValidationError):
        AgentSettings(_env_file=None, coordinator_url="192.0.2.10:9000")
    with pytest.raises(ValidationError):
        AgentSettings(_env_file=None, coordinator_url="http://192.0.2.10:9000")
    with pytest.raises(ValidationError):
        AgentSettings(_env_file=None, coordinator_url="http://localhost:9000")


def test_plain_http_is_allowed_for_literal_loopback_only() -> None:
    assert (
        AgentSettings(
            _env_file=None, coordinator_url="http://[::1]:8000"
        ).coordinator_url
        == "http://[::1]:8000"
    )


def test_plain_http_rejects_other_loopback_addresses() -> None:
    with pytest.raises(ValidationError):
        AgentSettings(_env_file=None, coordinator_url="http://127.0.0.2:8000")


def test_https_can_use_a_private_ca_bundle(tmp_path) -> None:
    bundle = tmp_path / "ca.pem"
    bundle.write_text("test CA", encoding="ascii")
    settings = AgentSettings(_env_file=None, ca_bundle=bundle)
    assert settings.ca_bundle == bundle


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
