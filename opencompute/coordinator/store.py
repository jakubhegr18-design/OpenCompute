"""Worker storage abstractions.

The API and business logic depend on the ``WorkerStore`` protocol, not on a
concrete database. Today an in-memory implementation is used; later a SQLite or
PostgreSQL adapter can implement the same interface without changing routes.
"""

from __future__ import annotations

import threading
from typing import Protocol

from .models import Worker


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

    def list(self) -> list[Worker]:
        """Return all registered workers."""


class InMemoryWorkerStore:
    """Thread-safe, process-local worker store.

    FastAPI runs synchronous endpoints in a worker thread, so a lock is used
    even though the GIL makes individual dictionary operations atomic. Data is
    intentionally lost when the process exits; persistence comes later.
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

    def list(self) -> list[Worker]:
        with self._lock:
            # Return a copy so callers cannot mutate internal state or iterate
            # while another request modifies the store.
            return list(self._workers.values())
