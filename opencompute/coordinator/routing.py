"""Deterministic, advisory worker recommendations based on reported state."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime, timedelta, timezone

from .models import (
    RoutingRequirements,
    Worker,
    WorkerRouteCandidate,
    WorkerRouteExclusion,
    RoutingResponse,
    WorkerStatus,
)

_LOAD_FIELDS = (
    ("cpu_percent", "cpu"),
    ("memory_percent", "memory"),
    ("gpu_utilization_percent", "gpu"),
    ("vram_percent", "vram"),
)


def recommend_workers(
    workers: Sequence[Worker],
    requirements: RoutingRequirements,
    *,
    now: datetime,
    metrics_max_age: timedelta,
) -> RoutingResponse:
    """Return eligible workers ranked by their least available headroom.

    Input order is preserved for equal scores, so the Coordinator's stable
    registration order is the deterministic tie breaker.
    """
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now must be timezone-aware")
    if metrics_max_age <= timedelta(0):
        raise ValueError("metrics_max_age must be greater than zero")
    current_time = now.astimezone(timezone.utc)

    candidates: list[tuple[int, WorkerRouteCandidate]] = []
    excluded: list[WorkerRouteExclusion] = []
    for insertion_index, worker in enumerate(workers):
        reason = _ineligible_reason(
            worker,
            requirements,
            now=current_time,
            metrics_max_age=metrics_max_age,
        )
        if reason is not None:
            excluded.append(
                WorkerRouteExclusion(worker_id=worker.worker_id, reason=reason)
            )
            continue

        fresh = _metrics_are_fresh(worker, current_time, metrics_max_age)
        candidate = WorkerRouteCandidate(
            worker_id=worker.worker_id,
            headroom_percent=_headroom(worker, fresh),
            unknown_metrics=_unknown_metrics(worker, fresh),
        )
        candidates.append((insertion_index, candidate))

    candidates.sort(
        key=lambda item: (
            item[1].headroom_percent is None,
            -(item[1].headroom_percent or 0.0),
            item[0],
        )
    )
    ranked = [candidate for _, candidate in candidates]
    return RoutingResponse(
        recommended_worker_id=ranked[0].worker_id if ranked else None,
        candidates=ranked,
        excluded=excluded,
    )


def _ineligible_reason(
    worker: Worker,
    requirements: RoutingRequirements,
    *,
    now: datetime,
    metrics_max_age: timedelta,
) -> str | None:
    if worker.status is not WorkerStatus.ONLINE:
        return "worker is offline"
    if not worker.accepting_tasks:
        return "worker reports that it is not accepting tasks"
    if not set(requirements.required_tags).issubset(worker.tags):
        return "worker is missing required tags"
    if worker.hardware.logical_cores < requirements.min_cpu_cores:
        return "reported logical CPU cores are below the requirement"

    needs_fresh_metrics = requirements.min_ram_mb > 0 or requirements.min_vram_mb > 0
    fresh = _metrics_are_fresh(worker, now, metrics_max_age)
    if needs_fresh_metrics and not fresh:
        return "fresh resource measurements are unavailable"

    if requirements.min_ram_mb > 0:
        available_ram = _available_ram_mb(worker)
        if available_ram is None:
            return "available RAM cannot be determined"
        if available_ram < requirements.min_ram_mb:
            return "reported available RAM is below the requirement"

    if requirements.min_vram_mb > 0:
        if worker.hardware.vram_mb is None or worker.hardware.gpu_model is None:
            return "worker does not report a GPU with VRAM"
        available_vram = _available_vram_mb(worker)
        if available_vram is None:
            return "available VRAM cannot be determined"
        if available_vram < requirements.min_vram_mb:
            return "reported available VRAM is below the requirement"

    return None


def _metrics_are_fresh(
    worker: Worker,
    now: datetime,
    max_age: timedelta,
) -> bool:
    metrics = worker.metrics
    if metrics is None:
        return False
    sampled_at = metrics.sampled_at
    if sampled_at.tzinfo is None or sampled_at.utcoffset() is None:
        return False
    age = now - sampled_at.astimezone(timezone.utc)
    return timedelta(0) <= age <= max_age


def _available_ram_mb(worker: Worker) -> float | None:
    metrics = worker.metrics
    if metrics is None:
        return None
    if metrics.memory_used_mb is not None:
        return max(0.0, worker.hardware.total_ram_mb - metrics.memory_used_mb)
    if metrics.memory_percent is not None:
        return worker.hardware.total_ram_mb * (100.0 - metrics.memory_percent) / 100.0
    return None


def _available_vram_mb(worker: Worker) -> float | None:
    metrics = worker.metrics
    total_vram = worker.hardware.vram_mb
    if metrics is None or total_vram is None:
        return None
    if metrics.vram_used_mb is not None:
        return max(0.0, total_vram - metrics.vram_used_mb)
    if metrics.vram_percent is not None:
        return total_vram * (100.0 - metrics.vram_percent) / 100.0
    return None


def _headroom(worker: Worker, fresh: bool) -> float | None:
    metrics = worker.metrics
    if not fresh or metrics is None:
        return None
    measured = [
        value
        for field, _name in _LOAD_FIELDS
        if (value := _load_percent(worker, field)) is not None
    ]
    return round(100.0 - max(measured), 1) if measured else None


def _unknown_metrics(worker: Worker, fresh: bool) -> list[str]:
    if not fresh or worker.metrics is None:
        return [name for _field, name in _LOAD_FIELDS]
    return [
        name for field, name in _LOAD_FIELDS if _load_percent(worker, field) is None
    ]


def _load_percent(worker: Worker, field: str) -> float | None:
    metrics = worker.metrics
    if metrics is None:
        return None
    direct = getattr(metrics, field)
    if direct is not None:
        return direct
    if field == "memory_percent" and metrics.memory_used_mb is not None:
        return metrics.memory_used_mb / worker.hardware.total_ram_mb * 100.0
    if (
        field == "vram_percent"
        and metrics.vram_used_mb is not None
        and worker.hardware.vram_mb
    ):
        return metrics.vram_used_mb / worker.hardware.vram_mb * 100.0
    return None
