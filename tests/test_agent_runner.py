"""Tests for the Worker Agent register/heartbeat lifecycle."""

from __future__ import annotations

import threading
from datetime import datetime, timezone
from typing import Any

from opencompute.agent.client import (
    CoordinatorResponseError,
    CoordinatorUnavailableError,
)
from opencompute.agent.config import AgentSettings
from opencompute.agent.runner import WorkerAgent
from opencompute.coordinator.models import (
    Worker,
    WorkerMetrics,
    WorkerRegistration,
    WorkerStatus,
)
from opencompute.hardware.models import CpuInfo, HardwareInfo, MemoryInfo

NOW = datetime(2026, 1, 1, 12, 0, 0, tzinfo=timezone.utc)


def make_settings(**overrides: object) -> AgentSettings:
    values: dict[str, object] = {
        "worker_id": "pc1",
        "heartbeat_interval_seconds": 0.001,
        "retry_interval_seconds": 0.001,
        # Real monitoring would call psutil and nvidia-smi on every heartbeat.
        # Tests that need metrics inject a deterministic sampler instead.
        "monitor_enabled": False,
    }
    values.update(overrides)
    return AgentSettings(_env_file=None, **values)


def make_hardware() -> HardwareInfo:
    return HardwareInfo(
        cpu=CpuInfo(model="Test CPU", physical_cores=4, logical_cores=8),
        memory=MemoryInfo(total_mb=16384),
    )


def make_worker(registration: WorkerRegistration) -> Worker:
    return Worker(
        **registration.model_dump(),
        status=WorkerStatus.ONLINE,
        registered_at=NOW,
        last_seen_at=NOW,
    )


class FakeClient:
    """Scriptable stand-in for ``CoordinatorClient``."""

    def __init__(
        self,
        *,
        register_errors: list[Exception | None] | None = None,
        heartbeat_errors: list[Exception | None] | None = None,
        stop_event: threading.Event | None = None,
        stop_after_heartbeats: int | None = None,
    ) -> None:
        self.registrations: list[WorkerRegistration] = []
        self.heartbeats: list[str] = []
        self.metrics: list[WorkerMetrics | None] = []
        self._register_errors = list(register_errors or [])
        self._heartbeat_errors = list(heartbeat_errors or [])
        self._stop_event = stop_event
        self._stop_after_heartbeats = stop_after_heartbeats

    def register(self, registration: WorkerRegistration) -> Worker:
        self.registrations.append(registration)
        self._raise_scripted(self._register_errors)
        return make_worker(registration)

    def heartbeat(
        self,
        worker_id: str,
        metrics: WorkerMetrics | None = None,
    ) -> Worker:
        self.heartbeats.append(worker_id)
        self.metrics.append(metrics)
        self._raise_scripted(self._heartbeat_errors)
        if (
            self._stop_event is not None
            and self._stop_after_heartbeats is not None
            and len(self.heartbeats) >= self._stop_after_heartbeats
        ):
            self._stop_event.set()
        return make_worker(
            WorkerRegistration(
                worker_id=worker_id,
                display_name="Test worker",
                simulated=False,
                hardware={
                    "cpu_model": "Test CPU",
                    "physical_cores": 4,
                    "logical_cores": 8,
                    "total_ram_mb": 16384,
                },
            )
        )

    @staticmethod
    def _raise_scripted(errors: list[Exception | None]) -> None:
        if errors:
            error = errors.pop(0)
            if error is not None:
                raise error


def test_registers_and_sends_heartbeats_until_stopped() -> None:
    stop = threading.Event()
    client = FakeClient(stop_event=stop, stop_after_heartbeats=2)
    agent = WorkerAgent(client, make_settings(), detector=make_hardware)  # type: ignore[arg-type]

    assert agent.run(stop) is True

    assert len(client.registrations) == 1
    assert client.registrations[0].worker_id == "pc1"
    assert client.heartbeats == ["pc1", "pc1"]
    assert client.metrics == [None, None]


def test_register_only_does_not_heartbeat() -> None:
    client = FakeClient()
    agent = WorkerAgent(client, make_settings(), detector=make_hardware)  # type: ignore[arg-type]

    assert agent.run(register_only=True) is True

    assert len(client.registrations) == 1
    assert client.heartbeats == []


def test_conflict_stops_without_sending_heartbeats() -> None:
    client = FakeClient(
        register_errors=[CoordinatorResponseError(409, "already registered")],
    )
    agent = WorkerAgent(client, make_settings(), detector=make_hardware)  # type: ignore[arg-type]

    assert agent.run() is False
    assert len(client.registrations) == 1
    assert client.heartbeats == []


def test_conflict_during_reregistration_stops_without_more_heartbeats() -> None:
    stop = threading.Event()
    client = FakeClient(
        register_errors=[None, CoordinatorResponseError(409, "already registered")],
        heartbeat_errors=[CoordinatorResponseError(404, "not found")],
        stop_event=stop,
        stop_after_heartbeats=5,
    )
    agent = WorkerAgent(client, make_settings(), detector=make_hardware)  # type: ignore[arg-type]

    assert agent.run(stop) is False
    assert len(client.registrations) == 2
    assert client.heartbeats == ["pc1"]


def test_transient_registration_failure_is_retried() -> None:
    client = FakeClient(
        register_errors=[CoordinatorUnavailableError("offline"), None],
    )
    agent = WorkerAgent(client, make_settings(), detector=make_hardware)  # type: ignore[arg-type]

    assert agent.run(register_only=True) is True
    assert len(client.registrations) == 2


def test_permanent_registration_rejection_stops() -> None:
    client = FakeClient(
        register_errors=[CoordinatorResponseError(422, "invalid hardware")],
    )
    agent = WorkerAgent(client, make_settings(), detector=make_hardware)  # type: ignore[arg-type]

    assert agent.run(register_only=True) is False
    assert len(client.registrations) == 1


def test_heartbeat_404_triggers_reregistration() -> None:
    stop = threading.Event()
    client = FakeClient(
        heartbeat_errors=[CoordinatorResponseError(404, "not found"), None],
        stop_event=stop,
        stop_after_heartbeats=2,
    )
    agent = WorkerAgent(client, make_settings(), detector=make_hardware)  # type: ignore[arg-type]

    assert agent.run(stop) is True
    assert len(client.registrations) == 2
    assert client.heartbeats == ["pc1", "pc1"]


def test_transient_heartbeat_failure_is_retried() -> None:
    stop = threading.Event()
    client = FakeClient(
        heartbeat_errors=[CoordinatorUnavailableError("offline"), None],
        stop_event=stop,
        stop_after_heartbeats=2,
    )
    agent = WorkerAgent(client, make_settings(), detector=make_hardware)  # type: ignore[arg-type]

    assert agent.run(stop) is True
    assert client.heartbeats == ["pc1", "pc1"]


def test_permanent_heartbeat_rejection_stops_with_failure() -> None:
    stop = threading.Event()
    client = FakeClient(
        heartbeat_errors=[CoordinatorResponseError(422, "rejected")],
    )
    agent = WorkerAgent(client, make_settings(), detector=make_hardware)  # type: ignore[arg-type]

    assert agent.run(stop) is False
    assert client.heartbeats == ["pc1"]


def test_heartbeats_carry_sampled_metrics() -> None:
    stop = threading.Event()
    client = FakeClient(stop_event=stop, stop_after_heartbeats=2)
    sample = WorkerMetrics(cpu_percent=12.5, memory_percent=40, sampled_at=NOW)
    agent = WorkerAgent(
        client,
        make_settings(monitor_enabled=True),
        detector=make_hardware,
        sampler=lambda: sample,
    )  # type: ignore[arg-type]

    assert agent.run(stop) is True

    assert client.heartbeats == ["pc1", "pc1"]
    assert client.metrics == [sample, sample]


def test_sampler_failure_sends_heartbeat_without_metrics() -> None:
    stop = threading.Event()
    client = FakeClient(stop_event=stop, stop_after_heartbeats=2)

    def failing_sampler() -> WorkerMetrics:
        raise RuntimeError("sampling failed")

    agent = WorkerAgent(
        client,
        make_settings(monitor_enabled=True),
        detector=make_hardware,
        sampler=failing_sampler,
    )  # type: ignore[arg-type]

    assert agent.run(stop) is True

    assert client.heartbeats == ["pc1", "pc1"]
    assert client.metrics == [None, None]


def test_disabled_monitoring_never_calls_the_sampler() -> None:
    stop = threading.Event()
    client = FakeClient(stop_event=stop, stop_after_heartbeats=2)

    def unexpected_sampler() -> WorkerMetrics:
        raise AssertionError("sampler must not be called when monitoring is off")

    agent = WorkerAgent(
        client,
        make_settings(monitor_enabled=False),
        detector=make_hardware,
        sampler=unexpected_sampler,
    )  # type: ignore[arg-type]

    assert agent.run(stop) is True

    assert client.heartbeats == ["pc1", "pc1"]
    assert client.metrics == [None, None]


def test_missing_hardware_stops_before_registration() -> None:
    client = FakeClient()
    agent = WorkerAgent(
        client,
        make_settings(),
        detector=lambda: HardwareInfo(),
    )  # type: ignore[arg-type]

    assert agent.run(register_only=True) is False
    assert client.registrations == []


def test_detector_failure_stops_before_registration() -> None:
    def failing_detector() -> Any:
        raise RuntimeError("detector failed")

    client = FakeClient()
    agent = WorkerAgent(client, make_settings(), detector=failing_detector)  # type: ignore[arg-type]

    assert agent.run(register_only=True) is False
    assert client.registrations == []


def test_stop_event_before_start_skips_registration_and_exits_cleanly() -> None:
    stop = threading.Event()
    stop.set()
    client = FakeClient()
    agent = WorkerAgent(client, make_settings(), detector=make_hardware)  # type: ignore[arg-type]

    assert agent.run(stop) is True
    assert client.registrations == []


def test_stop_during_registration_retry_exits_cleanly() -> None:
    stop = threading.Event()

    class StopDuringRegistrationClient(FakeClient):
        def register(self, registration: WorkerRegistration) -> Worker:
            self.registrations.append(registration)
            stop.set()
            raise CoordinatorUnavailableError("offline")

    client = StopDuringRegistrationClient()
    agent = WorkerAgent(client, make_settings(), detector=make_hardware)  # type: ignore[arg-type]

    assert agent.run(stop) is True
    assert len(client.registrations) == 1
