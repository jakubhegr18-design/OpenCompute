"""Business logic for registering, heartbeating and ageing out workers."""

from __future__ import annotations

from datetime import datetime, timedelta

from .clock import Clock, SystemClock
from .models import (
    Worker,
    WorkerMetrics,
    WorkerRegistration,
    WorkerStatus,
)
from .store import WorkerStore


class WorkerRegistry:
    """Coordinates worker state on top of a ``WorkerStore``."""

    def __init__(
        self,
        store: WorkerStore,
        *,
        clock: Clock | None = None,
        heartbeat_timeout: timedelta = timedelta(seconds=15),
    ) -> None:
        if heartbeat_timeout <= timedelta(0):
            raise ValueError("heartbeat_timeout must be greater than zero")
        self._store = store
        self._clock = clock or SystemClock()
        self._heartbeat_timeout = heartbeat_timeout

    def register(
        self,
        registration: WorkerRegistration,
        *,
        now: datetime | None = None,
    ) -> Worker:
        """Create and store an online worker from validated registration data.

        ``now`` is injectable so tests can assert timestamps deterministically.
        Duplicate IDs are rejected by the store and surface as
        ``DuplicateWorkerError``.
        """
        timestamp = now or self._clock.now()
        worker = Worker(
            **registration.model_dump(),
            status=WorkerStatus.ONLINE,
            registered_at=timestamp,
            last_seen_at=timestamp,
        )
        self._store.add(worker)
        return worker

    def enroll(
        self,
        registration: WorkerRegistration,
        *,
        enrollment_token_hash: str,
        worker_credential_hash: str,
        token_checked_at: datetime,
    ) -> tuple[Worker | None, str | None]:
        """Consume an enrollment token and atomically create/reuse its worker."""
        registered_at = self._clock.now()
        worker = Worker(
            **registration.model_dump(),
            status=WorkerStatus.ONLINE,
            registered_at=registered_at,
            last_seen_at=registered_at,
        )
        result = self._store.consume_enrollment_token(
            enrollment_token_hash,
            worker,
            worker_credential_hash,
            token_checked_at,
        )
        if result is not None:
            return None, result
        return self._store.get(registration.worker_id), None

    def heartbeat(
        self,
        worker_id: str,
        *,
        now: datetime | None = None,
        metrics: WorkerMetrics | None = None,
    ) -> Worker | None:
        """Refresh a worker's ``last_seen_at`` and mark it online.

        When ``metrics`` is provided, the sample is stored and compared with
        the worker's declared limits to update ``accepting_tasks``.

        Returns ``None`` when the worker is not registered. The store performs
        the read-modify-write atomically, so a concurrent offline sweep cannot
        leave a heartbeating worker offline.
        """
        worker = self._store.get(worker_id)
        if worker is None:
            return None

        accepting_tasks = worker.limits.allows(metrics) if metrics is not None else None
        return self._store.record_heartbeat(
            worker_id,
            now or self._clock.now(),
            metrics=metrics,
            accepting_tasks=accepting_tasks,
        )

    def mark_stale_workers_offline(
        self,
        *,
        now: datetime | None = None,
    ) -> list[Worker]:
        """Mark online workers offline when their last heartbeat is too old."""
        current_time = now or self._clock.now()
        cutoff = current_time - self._heartbeat_timeout
        return self._store.mark_stale_offline(cutoff)

    def get(self, worker_id: str) -> Worker | None:
        """Return a worker by ID, or ``None`` if it is not registered."""
        return self._store.get(worker_id)

    def list_workers(
        self,
        *,
        status: WorkerStatus | None = None,
    ) -> list[Worker]:
        """Return registered workers in registration order, optionally filtered."""
        return self._store.list(status)
