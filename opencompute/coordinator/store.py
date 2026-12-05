"""Worker storage abstractions.

The API and business logic depend on the ``WorkerStore`` protocol, not on a
concrete database. Today an in-memory implementation is used; later a SQLite or
PostgreSQL adapter can implement the same interface without changing routes.

The protocol's heartbeat and stale-worker methods are intentionally atomic.
That is what prevents an offline sweep from overwriting a heartbeat that is
being processed concurrently.
"""

from __future__ import annotations

import threading
from datetime import datetime
from typing import Protocol

from .models import Worker, WorkerMetrics, WorkerStatus


class DuplicateWorkerError(Exception):
    """Raised when a worker ID is already registered."""

    def __init__(self, worker_id: str) -> None:
        super().__init__(f"Worker '{worker_id}' is already registered")
        self.worker_id = worker_id


class WorkerStore(Protocol):
    """Minimal persistence contract used by the Coordinator."""

    def add(self, worker: Worker) -> None:
        """Store a new worker, or raise ``DuplicateWorkerError``."""

    def get(self, worker_id: str) -> Worker | None:
        """Return a worker by ID, or ``None`` if it is unknown."""

    def list(self, status: WorkerStatus | None = None) -> list[Worker]:
        """Return workers, optionally filtered by status."""

    def record_heartbeat(
        self,
        worker_id: str,
        seen_at: datetime,
        *,
        metrics: WorkerMetrics | None = None,
        accepting_tasks: bool | None = None,
    ) -> Worker | None:
        """Atomically mark a worker online and refresh ``last_seen_at``.

        When ``metrics`` is provided it replaces the stored sample, and
        ``accepting_tasks`` replaces the stored flag if it is not ``None``.
        Returns the updated worker, or ``None`` if the ID is unknown.
        """

    def mark_stale_offline(self, cutoff: datetime) -> list[Worker]:
        """Atomically mark stale online workers offline.

        A worker is stale when ``last_seen_at <= cutoff``. Returns the workers
        that transitioned to offline during this call.
        """


class InMemoryWorkerStore:
    """Thread-safe, process-local worker store.

    FastAPI runs synchronous endpoints in a worker thread, so a lock protects
    read-modify-write operations. Data is intentionally lost when the process
    exits; persistence comes later.
    """

    def __init__(self) -> None:
        self._workers: dict[str, Worker] = {}
        self._lock = threading.Lock()

    def add(self, worker: Worker) -> None:
        with self._lock:
            if worker.worker_id in self._workers:
                raise DuplicateWorkerError(worker.worker_id)
            self._workers[worker.worker_id] = worker

    def get(self, worker_id: str) -> Worker | None:
        with self._lock:
            return self._workers.get(worker_id)

    def list(self, status: WorkerStatus | None = None) -> list[Worker]:
        with self._lock:
            workers = list(self._workers.values())

        if status is None:
            return workers
        return [worker for worker in workers if worker.status is status]

    def record_heartbeat(
        self,
        worker_id: str,
        seen_at: datetime,
        *,
        metrics: WorkerMetrics | None = None,
        accepting_tasks: bool | None = None,
    ) -> Worker | None:
        with self._lock:
            worker = self._workers.get(worker_id)
            if worker is None:
                return None

            # Replacing the frozen model keeps stored workers immutable from
            # the perspective of API callers.
            update: dict[str, object] = {
                "last_seen_at": seen_at,
                "status": WorkerStatus.ONLINE,
            }
            if metrics is not None:
                update["metrics"] = metrics
                if accepting_tasks is not None:
                    update["accepting_tasks"] = accepting_tasks

            updated = worker.model_copy(update=update)
            self._workers[worker_id] = updated
            return updated

    def mark_stale_offline(self, cutoff: datetime) -> list[Worker]:
        with self._lock:
            offline: list[Worker] = []
            for worker_id, worker in self._workers.items():
                if (
                    worker.status is WorkerStatus.ONLINE
                    and worker.last_seen_at <= cutoff
                ):
                    updated = worker.model_copy(update={"status": WorkerStatus.OFFLINE})
                    self._workers[worker_id] = updated
                    offline.append(updated)
            return offline
