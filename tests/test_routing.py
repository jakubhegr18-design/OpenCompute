"""Tests for deterministic advisory worker routing."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from opencompute.coordinator.models import (
    HardwareInfo,
    RoutingRequirements,
    Worker,
    WorkerMetrics,
    WorkerStatus,
)
from opencompute.coordinator.routing import recommend_workers

NOW = datetime(2026, 1, 1, 12, 0, 0, tzinfo=timezone.utc)
MAX_AGE = timedelta(seconds=15)


def make_worker(
    worker_id: str,
    *,
    metrics: WorkerMetrics | None = None,
    status: WorkerStatus = WorkerStatus.ONLINE,
    accepting_tasks: bool = True,
    tags: list[str] | None = None,
    logical_cores: int = 8,
    total_ram_mb: int = 16_000,
    vram_mb: int | None = 8_000,
) -> Worker:
    hardware = HardwareInfo(
        cpu_model="Test CPU",
        physical_cores=min(4, logical_cores),
        logical_cores=logical_cores,
        total_ram_mb=total_ram_mb,
        gpu_model="Test GPU" if vram_mb is not None else None,
        vram_mb=vram_mb,
    )
    return Worker(
        worker_id=worker_id,
        display_name=worker_id,
        simulated=True,
        hardware=hardware,
        tags=tags or [],
        status=status,
        metrics=metrics,
        accepting_tasks=accepting_tasks,
        registered_at=NOW - timedelta(minutes=1),
        last_seen_at=NOW,
    )


def make_metrics(**values: object) -> WorkerMetrics:
    return WorkerMetrics(sampled_at=NOW - timedelta(seconds=1), **values)


def test_ranks_by_lowest_reported_load_and_preserves_ties() -> None:
    first = make_worker(
        "first",
        metrics=make_metrics(cpu_percent=20, memory_percent=30),
    )
    tied = make_worker(
        "tied",
        metrics=make_metrics(cpu_percent=20, memory_percent=30),
    )
    busier = make_worker("busier", metrics=make_metrics(cpu_percent=45))

    result = recommend_workers(
        [first, tied, busier],
        RoutingRequirements(),
        now=NOW,
        metrics_max_age=MAX_AGE,
    )

    assert result.recommended_worker_id == "first"
    assert [candidate.worker_id for candidate in result.candidates] == [
        "first",
        "tied",
        "busier",
    ]
    assert result.candidates[0].headroom_percent == 70
    assert result.advisory is True


def test_excludes_offline_unavailable_small_and_untagged_workers() -> None:
    workers = [
        make_worker("offline", status=WorkerStatus.OFFLINE),
        make_worker("busy", accepting_tasks=False),
        make_worker("small", logical_cores=2),
        make_worker("untagged", tags=["cpu"]),
    ]
    requirements = RoutingRequirements(min_cpu_cores=4, required_tags=["gpu"])

    result = recommend_workers(
        workers,
        requirements,
        now=NOW,
        metrics_max_age=MAX_AGE,
    )

    assert result.recommended_worker_id is None
    assert [item.worker_id for item in result.excluded] == [
        "offline",
        "busy",
        "small",
        "untagged",
    ]


def test_ram_and_vram_require_fresh_measurements_and_fit_available_capacity() -> None:
    worker = make_worker(
        "worker",
        metrics=make_metrics(memory_used_mb=10_000, vram_used_mb=6_000),
    )
    requirements = RoutingRequirements(min_ram_mb=5_000, min_vram_mb=2_000)
    fits = recommend_workers([worker], requirements, now=NOW, metrics_max_age=MAX_AGE)
    assert fits.recommended_worker_id == "worker"

    does_not_fit = recommend_workers(
        [worker],
        RoutingRequirements(min_ram_mb=7_000),
        now=NOW,
        metrics_max_age=MAX_AGE,
    )
    assert does_not_fit.candidates == []
    assert "available RAM" in does_not_fit.excluded[0].reason


def test_stale_missing_naive_and_future_metrics_are_not_used_as_headroom() -> None:
    stale = make_worker(
        "stale",
        metrics=WorkerMetrics(
            cpu_percent=1,
            sampled_at=NOW - timedelta(seconds=30),
        ),
    )
    naive = make_worker(
        "naive",
        metrics=WorkerMetrics(cpu_percent=1, sampled_at=NOW.replace(tzinfo=None)),
    )
    future = make_worker(
        "future",
        metrics=WorkerMetrics(cpu_percent=1, sampled_at=NOW + timedelta(seconds=1)),
    )
    missing = make_worker("missing")

    result = recommend_workers(
        [stale, naive, future, missing],
        RoutingRequirements(),
        now=NOW,
        metrics_max_age=MAX_AGE,
    )

    assert result.recommended_worker_id == "stale"
    assert all(candidate.headroom_percent is None for candidate in result.candidates)
    assert all(candidate.unknown_metrics for candidate in result.candidates)
    required_ram = recommend_workers(
        [stale],
        RoutingRequirements(min_ram_mb=1),
        now=NOW,
        metrics_max_age=MAX_AGE,
    )
    assert required_ram.candidates == []
    assert "fresh resource measurements" in required_ram.excluded[0].reason


def test_uses_percent_metrics_when_exact_used_amount_is_missing() -> None:
    worker = make_worker(
        "worker",
        metrics=make_metrics(memory_percent=50, vram_percent=50),
    )
    result = recommend_workers(
        [worker],
        RoutingRequirements(min_ram_mb=7_000, min_vram_mb=3_000),
        now=NOW,
        metrics_max_age=MAX_AGE,
    )
    assert result.recommended_worker_id == "worker"


def test_rejects_timezone_naive_router_clock() -> None:
    try:
        recommend_workers(
            [],
            RoutingRequirements(),
            now=NOW.replace(tzinfo=None),
            metrics_max_age=MAX_AGE,
        )
    except ValueError as exc:
        assert "timezone-aware" in str(exc)
    else:
        raise AssertionError("naive routing clock should fail")
