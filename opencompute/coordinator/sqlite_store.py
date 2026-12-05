"""SQLite-backed worker store for the Coordinator."""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from collections.abc import Iterator
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from .database_security import secure_database_directory, secure_database_file
from .migrations import apply_migrations
from .models import Worker, WorkerMetrics, WorkerStatus
from .process_lock import CoordinatorProcessLock
from .store import DuplicateWorkerError

_TIMESTAMP_FORMAT = "%Y-%m-%dT%H:%M:%S.%fZ"


def _format_timestamp(value: datetime) -> str:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("Database timestamps must be timezone-aware")
    return value.astimezone(timezone.utc).strftime(_TIMESTAMP_FORMAT)


def _parse_timestamp(value: str) -> datetime:
    parsed = datetime.strptime(value, _TIMESTAMP_FORMAT)
    return parsed.replace(tzinfo=timezone.utc)


class SQLiteWorkerStore:
    """Persistent implementation of the Coordinator ``WorkerStore`` contract.

    Connections are opened per operation. ``initialize`` holds a process lock
    until ``close`` so this database has one active Coordinator owner.
    """

    def __init__(self, path: Path, *, busy_timeout_seconds: float = 5.0) -> None:
        if busy_timeout_seconds <= 0:
            raise ValueError("busy_timeout_seconds must be greater than zero")
        self.path = Path(path)
        self.busy_timeout_seconds = busy_timeout_seconds
        self._lock = CoordinatorProcessLock(
            self.path.with_name(self.path.name + ".lock")
        )
        self._initialized = False

    def initialize(self) -> None:
        if self._initialized:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        secure_database_directory(self.path.parent, self.path)
        self._lock.acquire()
        try:
            secure_database_file(self._lock.path)
            connection = sqlite3.connect(
                self.path,
                timeout=self.busy_timeout_seconds,
                isolation_level=None,
            )
            try:
                secure_database_file(self.path)
                mode = connection.execute("PRAGMA journal_mode = WAL").fetchone()[0]
                if str(mode).lower() != "wal":
                    raise RuntimeError(f"SQLite refused WAL mode (reported {mode!r})")
                self._configure_connection(connection)
                integrity = connection.execute("PRAGMA quick_check").fetchone()[0]
                if integrity != "ok":
                    raise RuntimeError(f"SQLite integrity check failed: {integrity}")
                connection.row_factory = sqlite3.Row
                apply_migrations(
                    connection,
                    applied_at=_format_timestamp(datetime.now(timezone.utc)),
                )
                for row in connection.execute(
                    "SELECT * FROM workers ORDER BY insertion_order"
                ).fetchall():
                    self._worker_from_row(row)
                connection.execute(
                    "UPDATE workers SET status = ? WHERE status = ?",
                    (WorkerStatus.OFFLINE.value, WorkerStatus.ONLINE.value),
                )
            finally:
                connection.close()
            for suffix in ("-wal", "-shm"):
                sidecar = self.path.with_name(self.path.name + suffix)
                if sidecar.exists():
                    secure_database_file(sidecar)
            self._initialized = True
        except Exception:
            self._lock.release()
            raise

    def close(self) -> None:
        self._initialized = False
        self._lock.release()

    def add(self, worker: Worker) -> None:
        with self._connection() as connection:
            try:
                connection.execute("BEGIN IMMEDIATE")
                connection.execute(
                    """INSERT INTO workers (
                        worker_id, display_name, simulated, hardware_json,
                        tags_json, limits_json, agent_version, status,
                        metrics_json, accepting_tasks, registered_at, last_seen_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    self._worker_values(worker),
                )
                connection.commit()
            except sqlite3.IntegrityError as exc:
                connection.rollback()
                if "workers.worker_id" in str(exc) or "UNIQUE constraint" in str(exc):
                    raise DuplicateWorkerError(worker.worker_id) from exc
                raise
            except Exception:
                connection.rollback()
                raise

    def get(self, worker_id: str) -> Worker | None:
        with self._connection() as connection:
            row = connection.execute(
                "SELECT * FROM workers WHERE worker_id = ?", (worker_id,)
            ).fetchone()
            return self._worker_from_row(row) if row is not None else None

    def list(self, status: WorkerStatus | None = None) -> list[Worker]:
        with self._connection() as connection:
            if status is None:
                rows = connection.execute(
                    "SELECT * FROM workers ORDER BY insertion_order"
                ).fetchall()
            else:
                rows = connection.execute(
                    "SELECT * FROM workers WHERE status = ? ORDER BY insertion_order",
                    (status.value,),
                ).fetchall()
            return [self._worker_from_row(row) for row in rows]

    def record_heartbeat(
        self,
        worker_id: str,
        seen_at: datetime,
        *,
        metrics: WorkerMetrics | None = None,
        accepting_tasks: bool | None = None,
    ) -> Worker | None:
        with self._connection() as connection:
            try:
                connection.execute("BEGIN IMMEDIATE")
                updates = ["last_seen_at = ?", "status = ?"]
                values: list[Any] = [
                    _format_timestamp(seen_at),
                    WorkerStatus.ONLINE.value,
                ]
                if metrics is not None:
                    updates.append("metrics_json = ?")
                    values.append(self._metrics_json(metrics))
                    if accepting_tasks is not None:
                        updates.append("accepting_tasks = ?")
                        values.append(int(accepting_tasks))
                values.append(worker_id)
                cursor = connection.execute(
                    f"UPDATE workers SET {', '.join(updates)} WHERE worker_id = ?",
                    values,
                )
                row = (
                    connection.execute(
                        "SELECT * FROM workers WHERE worker_id = ?", (worker_id,)
                    ).fetchone()
                    if cursor.rowcount
                    else None
                )
                connection.commit()
            except Exception:
                connection.rollback()
                raise
            return self._worker_from_row(row) if row is not None else None

    def mark_stale_offline(self, cutoff: datetime) -> list[Worker]:
        cutoff_text = _format_timestamp(cutoff)
        with self._connection() as connection:
            try:
                connection.execute("BEGIN IMMEDIATE")
                rows = connection.execute(
                    """SELECT worker_id FROM workers
                       WHERE status = ? AND last_seen_at <= ?
                       ORDER BY insertion_order""",
                    (WorkerStatus.ONLINE.value, cutoff_text),
                ).fetchall()
                worker_ids = [row["worker_id"] for row in rows]
                if worker_ids:
                    connection.executemany(
                        "UPDATE workers SET status = ? WHERE worker_id = ? AND status = ?",
                        [
                            (WorkerStatus.OFFLINE.value, worker_id, WorkerStatus.ONLINE.value)
                            for worker_id in worker_ids
                        ],
                    )
                updated_rows = [
                    connection.execute(
                        "SELECT * FROM workers WHERE worker_id = ?", (worker_id,)
                    ).fetchone()
                    for worker_id in worker_ids
                ]
                connection.commit()
            except Exception:
                connection.rollback()
                raise
            return [self._worker_from_row(row) for row in updated_rows]

    @contextmanager
    def _connection(self) -> Iterator[sqlite3.Connection]:
        if not self._initialized:
            raise RuntimeError("SQLiteWorkerStore.initialize() must run first")
        connection = sqlite3.connect(
            self.path,
            timeout=self.busy_timeout_seconds,
            isolation_level=None,
        )
        connection.row_factory = sqlite3.Row
        try:
            self._configure_connection(connection)
            yield connection
        except Exception:
            connection.close()
            raise
        else:
            connection.close()

    def _configure_connection(self, connection: sqlite3.Connection) -> None:
        timeout_ms = int(self.busy_timeout_seconds * 1000)
        connection.execute(f"PRAGMA busy_timeout = {timeout_ms}")
        connection.execute("PRAGMA foreign_keys = ON")
        foreign_keys = connection.execute("PRAGMA foreign_keys").fetchone()[0]
        if foreign_keys != 1:
            raise RuntimeError("SQLite foreign-key enforcement is disabled")
        journal_mode = connection.execute("PRAGMA journal_mode").fetchone()[0]
        if str(journal_mode).lower() != "wal":
            raise RuntimeError("SQLite database is not in WAL mode")

    @staticmethod
    def _worker_values(worker: Worker) -> tuple[Any, ...]:
        return (
            worker.worker_id,
            worker.display_name,
            int(worker.simulated),
            worker.hardware.model_dump_json(),
            json.dumps(worker.tags, separators=(",", ":")),
            worker.limits.model_dump_json(),
            worker.agent_version,
            worker.status.value,
            SQLiteWorkerStore._metrics_json(worker.metrics)
            if worker.metrics is not None
            else None,
            int(worker.accepting_tasks),
            _format_timestamp(worker.registered_at),
            _format_timestamp(worker.last_seen_at),
        )

    @staticmethod
    def _metrics_json(metrics: WorkerMetrics) -> str:
        values = metrics.model_dump(mode="json")
        values["sampled_at"] = _format_timestamp(metrics.sampled_at)
        return json.dumps(values, separators=(",", ":"))

    @staticmethod
    def _worker_from_row(row: sqlite3.Row) -> Worker:
        try:
            metrics_data = json.loads(row["metrics_json"]) if row["metrics_json"] else None
            if metrics_data is not None:
                metrics_data["sampled_at"] = _parse_timestamp(metrics_data["sampled_at"])
            return Worker.model_validate(
                {
                    "worker_id": row["worker_id"],
                    "display_name": row["display_name"],
                    "simulated": bool(row["simulated"]),
                    "hardware": json.loads(row["hardware_json"]),
                    "tags": json.loads(row["tags_json"]),
                    "limits": json.loads(row["limits_json"]),
                    "agent_version": row["agent_version"],
                    "status": row["status"],
                    "metrics": metrics_data,
                    "accepting_tasks": bool(row["accepting_tasks"]),
                    "registered_at": _parse_timestamp(row["registered_at"]),
                    "last_seen_at": _parse_timestamp(row["last_seen_at"]),
                }
            )
        except (ValueError, KeyError, TypeError, ValidationError, json.JSONDecodeError) as exc:
            raise RuntimeError("Persisted worker record is invalid") from exc
