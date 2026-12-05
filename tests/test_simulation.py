"""Tests for the multi-worker local simulation launcher."""

from __future__ import annotations

import threading

import pytest

import opencompute.simulation as simulation


def test_builds_unique_simulated_workers() -> None:
    workers = simulation.build_worker_settings(
        count=3,
        worker_id_prefix="pc1-sim",
        display_name_prefix="Test worker",
        coordinator_url="http://127.0.0.1:8000",
        heartbeat_interval_seconds=2.0,
    )

    assert [worker.worker_id for worker in workers] == [
        "pc1-sim-01",
        "pc1-sim-02",
        "pc1-sim-03",
    ]
    assert all(worker.simulated for worker in workers)
    assert all(worker.tags == ["simulation"] for worker in workers)
    assert all(not worker.monitor_enabled for worker in workers)


@pytest.mark.parametrize("count", [0, simulation.MAX_SIMULATED_WORKERS + 1])
def test_rejects_worker_count_out_of_range(count: int) -> None:
    with pytest.raises(ValueError, match="workers must be between"):
        simulation.build_worker_settings(
            count=count,
            worker_id_prefix="sim",
            display_name_prefix="Sim",
            coordinator_url="http://127.0.0.1:8000",
            heartbeat_interval_seconds=5.0,
        )


def test_rejects_invalid_worker_ids_before_starting_any_worker() -> None:
    with pytest.raises(ValueError):
        simulation.build_worker_settings(
            count=2,
            worker_id_prefix="bad prefix",
            display_name_prefix="Sim",
            coordinator_url="http://127.0.0.1:8000",
            heartbeat_interval_seconds=5.0,
        )


def test_run_stops_all_workers_when_one_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    workers = simulation.build_worker_settings(
        count=3,
        worker_id_prefix="sim",
        display_name_prefix="Sim",
        coordinator_url="http://127.0.0.1:8000",
        heartbeat_interval_seconds=5.0,
    )
    completed: list[str] = []

    def fake_run_worker(settings, stop: threading.Event) -> bool:
        if settings.worker_id == "sim-01":
            return False
        assert stop.wait(2.0)
        completed.append(settings.worker_id)
        return True

    monkeypatch.setattr(simulation, "_run_worker", fake_run_worker)

    assert simulation.run_simulation(workers) is False
    assert set(completed) == {"sim-02", "sim-03"}


def test_run_stops_workers_when_requested(monkeypatch: pytest.MonkeyPatch) -> None:
    workers = simulation.build_worker_settings(
        count=2,
        worker_id_prefix="sim",
        display_name_prefix="Sim",
        coordinator_url="http://127.0.0.1:8000",
        heartbeat_interval_seconds=5.0,
    )
    stop = threading.Event()
    entered: list[str] = []

    def fake_run_worker(settings, worker_stop: threading.Event) -> bool:
        entered.append(settings.worker_id)
        assert worker_stop.wait(2.0)
        return True

    monkeypatch.setattr(simulation, "_run_worker", fake_run_worker)
    stopper = threading.Timer(0.05, stop.set)
    stopper.start()
    try:
        assert simulation.run_simulation(workers, stop) is True
    finally:
        stopper.cancel()
    assert set(entered) == {"sim-01", "sim-02"}


def test_run_rejects_real_worker_settings() -> None:
    worker = simulation.build_worker_settings(
        count=1,
        worker_id_prefix="sim",
        display_name_prefix="Sim",
        coordinator_url="http://127.0.0.1:8000",
        heartbeat_interval_seconds=5.0,
    )[0]
    worker.simulated = False
    with pytest.raises(ValueError, match="marked simulated"):
        simulation.run_simulation([worker])


def test_run_passes_the_matching_enrollment_token_to_each_worker(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    workers = simulation.build_worker_settings(
        count=2,
        worker_id_prefix="sim",
        display_name_prefix="Sim",
        coordinator_url="http://127.0.0.1:8000",
        heartbeat_interval_seconds=5.0,
    )
    received: dict[str, str] = {}

    def fake_run_worker(settings, stop: threading.Event, token_provider=None) -> bool:
        assert token_provider is not None
        received[settings.worker_id] = token_provider()
        return True

    monkeypatch.setattr(simulation, "_run_worker", fake_run_worker)
    assert simulation.run_simulation(
        workers,
        enrollment_tokens={"sim-01": "token-a", "sim-02": "token-b"},
    )
    assert received == {"sim-01": "token-a", "sim-02": "token-b"}
