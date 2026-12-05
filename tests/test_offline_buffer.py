"""Tests for the bounded local offline metric buffer."""

from __future__ import annotations

from datetime import datetime, timezone

from opencompute.agent.offline_buffer import OfflineMetricBuffer
from opencompute.coordinator.models import WorkerMetrics


def sample(second: int) -> WorkerMetrics:
    return WorkerMetrics(
        cpu_percent=second,
        sampled_at=datetime(2026, 1, 1, 12, 0, second, tzinfo=timezone.utc),
    )


def test_buffer_is_bounded_and_round_trips(tmp_path) -> None:
    buffer = OfflineMetricBuffer(tmp_path / "metrics.json", max_samples=2)
    buffer.save([sample(1), sample(2), sample(3)])

    restored = buffer.load()
    assert [item.cpu_percent for item in restored] == [2, 3]


def test_empty_buffer_is_created_safely(tmp_path) -> None:
    buffer = OfflineMetricBuffer(tmp_path / "metrics.json", max_samples=2)
    assert buffer.load() == []
    buffer.save([])
    assert buffer.load() == []
