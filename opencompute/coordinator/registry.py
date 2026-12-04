"""Business logic for registering and looking up workers."""

from __future__ import annotations

from datetime import datetime, timezone

from .models import Worker, WorkerRegistration, WorkerStatus
from .store import WorkerStore


class WorkerRegistry:
    """Coordinates worker registration on top of a ``WorkerStore``."""

    def __init__(self, store: WorkerStore) -> None:
        self._store = store

    def register(
        self,
        registration: WorkerRegistration,
        *,
        now: datetime | None = None,
    ) -> Worker:
        """Create and store a worker from validated registration data.

        ``now`` is injectable so tests can assert timestamps deterministically.
        Duplicate IDs are rejected by the store and surface as
        ``DuplicateWorkerError``.
        """
        timestamp = now or datetime.now(timezone.utc)
        worker = Worker(
            **registration.model_dump(),
            status=WorkerStatus.ONLINE,
            registered_at=timestamp,
            last_seen_at=timestamp,
        )
        self._store.add(worker)
        return worker

    def get(self, worker_id: str) -> Worker | None:
        """Return a worker by ID, or ``None`` if it is not registered."""
        return self._store.get(worker_id)

    def list_workers(self) -> list[Worker]:
        """Return all registered workers in registration order."""
        return self._store.list()
