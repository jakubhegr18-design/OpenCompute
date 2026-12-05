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


class WorkerCapacityError(Exception):
    """Raised when the maximum registered worker count is reached."""


MAX_REGISTERED_WORKERS = 1000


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

    def __init__(self, *, max_workers: int = MAX_REGISTERED_WORKERS) -> None:
        if max_workers < 1:
            raise ValueError("max_workers must be positive")
        self.max_workers = max_workers
        self._workers: dict[str, Worker] = {}
        self._lock = threading.Lock()
        self._worker_credentials: dict[str, tuple[str, datetime | None]] = {}
        self._enrollment_tokens: dict[
            str, tuple[str | None, datetime, datetime | None, str | None]
        ] = {}
        self._admin_credentials: dict[str, tuple[datetime, datetime | None]] = {}
        self._audit_events: list[dict[str, str | None]] = []

    def add(self, worker: Worker) -> None:
        with self._lock:
            if worker.worker_id in self._workers:
                raise DuplicateWorkerError(worker.worker_id)
            if len(self._workers) >= self.max_workers:
                raise WorkerCapacityError("Maximum registered worker count reached")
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
            if worker.status is WorkerStatus.OFFLINE:
                self._append_audit(
                    seen_at, "worker_online", worker_id, None, None, None
                )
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
                    self._append_audit(
                        datetime.now(cutoff.tzinfo),
                        "worker_offline",
                        worker_id,
                        None,
                        None,
                        "heartbeat_timeout",
                    )
            return offline

    def create_enrollment_token(
        self,
        token_hash: str,
        expected_worker_id: str | None,
        created_at: datetime,
        expires_at: datetime,
    ) -> None:
        with self._lock:
            self._enrollment_tokens[token_hash] = (
                expected_worker_id,
                created_at,
                expires_at,
                None,
            )

    def consume_enrollment_token(
        self,
        token_hash: str,
        worker: Worker,
        worker_credential_hash: str,
        now: datetime,
    ) -> str | None:
        with self._lock:
            token = self._enrollment_tokens.get(token_hash)
            if token is None or token[3] is not None:
                return "invalid"
            expected_worker_id, _created, expires_at, _used_by = token
            if expires_at <= now:
                return "expired"
            if (
                expected_worker_id is not None
                and expected_worker_id != worker.worker_id
            ):
                return "identity_mismatch"
            if any(
                worker_id == worker.worker_id and revoked_at is None
                for worker_id, revoked_at in self._worker_credentials.values()
            ):
                return "already_enrolled"
            existing = self._workers.get(worker.worker_id)
            if existing is None and len(self._workers) >= self.max_workers:
                return "capacity"
            if existing is not None:
                worker = worker.model_copy(
                    update={"registered_at": existing.registered_at}
                )
            self._workers[worker.worker_id] = worker
            self._worker_credentials[worker_credential_hash] = (
                worker.worker_id,
                None,
            )
            self._enrollment_tokens[token_hash] = (
                expected_worker_id,
                token[1],
                expires_at,
                worker.worker_id,
            )
            self._append_audit(
                now, "worker_enrolled", worker.worker_id, None, None, None
            )
            return None

    def authenticate_worker(self, credential_hash: str) -> str | None:
        with self._lock:
            credential = self._worker_credentials.get(credential_hash)
            if credential is None or credential[1] is not None:
                return None
            return credential[0]

    def create_admin_credential(
        self,
        credential_hash: str,
        created_at: datetime,
        *,
        replacing_hash: str | None = None,
    ) -> bool:
        with self._lock:
            active = [
                token_hash
                for token_hash, (_created, revoked) in self._admin_credentials.items()
                if revoked is None
            ]
            if replacing_hash is None and active:
                return False
            if replacing_hash is not None:
                if replacing_hash not in active:
                    return False
                self._admin_credentials[replacing_hash] = (
                    self._admin_credentials[replacing_hash][0],
                    created_at,
                )
            self._admin_credentials[credential_hash] = (created_at, None)
            event = (
                "admin_credential_rotated"
                if replacing_hash is not None
                else "admin_credential_created"
            )
            self._append_audit(created_at, event, None, None, None, None)
            return True

    def authenticate_admin(self, credential_hash: str) -> bool:
        with self._lock:
            credential = self._admin_credentials.get(credential_hash)
            return credential is not None and credential[1] is None

    def revoke_worker_credential(self, worker_id: str, now: datetime) -> bool:
        with self._lock:
            hashes = [
                token_hash
                for token_hash, (
                    bound_worker_id,
                    revoked_at,
                ) in self._worker_credentials.items()
                if bound_worker_id == worker_id and revoked_at is None
            ]
            if not hashes:
                return False
            for token_hash in hashes:
                self._worker_credentials[token_hash] = (worker_id, now)
            worker = self._workers.get(worker_id)
            if worker is not None:
                self._workers[worker_id] = worker.model_copy(
                    update={"status": WorkerStatus.OFFLINE}
                )
            self._append_audit(
                now, "worker_credential_revoked", worker_id, None, None, None
            )
            return True

    def append_audit_event(
        self,
        occurred_at: datetime,
        event_type: str,
        worker_id: str | None,
        remote_address: str | None,
        request_id: str | None,
        reason_code: str | None,
    ) -> None:
        with self._lock:
            self._append_audit(
                occurred_at,
                event_type,
                worker_id,
                remote_address,
                request_id,
                reason_code,
            )

    def list_audit_events(self, limit: int) -> list[dict[str, str | None]]:
        with self._lock:
            return list(reversed(self._audit_events[-limit:]))

    def _append_audit(
        self,
        occurred_at: datetime,
        event_type: str,
        worker_id: str | None,
        remote_address: str | None,
        request_id: str | None,
        reason_code: str | None,
    ) -> None:
        self._audit_events.append(
            {
                "occurred_at": occurred_at.isoformat(),
                "event_type": event_type,
                "worker_id": worker_id,
                "remote_address": remote_address,
                "request_id": request_id,
                "reason_code": reason_code,
            }
        )
        del self._audit_events[:-10_000]
