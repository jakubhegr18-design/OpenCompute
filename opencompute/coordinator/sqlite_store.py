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
from .store import MAX_REGISTERED_WORKERS, DuplicateWorkerError, WorkerCapacityError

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

    def __init__(
        self,
        path: Path,
        *,
        busy_timeout_seconds: float = 5.0,
        max_workers: int = MAX_REGISTERED_WORKERS,
    ) -> None:
        if busy_timeout_seconds <= 0:
            raise ValueError("busy_timeout_seconds must be greater than zero")
        if max_workers < 1:
            raise ValueError("max_workers must be positive")
        self.path = Path(path)
        self.busy_timeout_seconds = busy_timeout_seconds
        self.max_workers = max_workers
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
                connection.execute("BEGIN IMMEDIATE")
                online_workers = connection.execute(
                    "SELECT worker_id FROM workers WHERE status = ?",
                    (WorkerStatus.ONLINE.value,),
                ).fetchall()
                if online_workers:
                    started_at = datetime.now(timezone.utc)
                    connection.execute(
                        "UPDATE workers SET status = ? WHERE status = ?",
                        (WorkerStatus.OFFLINE.value, WorkerStatus.ONLINE.value),
                    )
                    for row in online_workers:
                        self._insert_audit(
                            connection,
                            started_at,
                            "worker_offline",
                            row["worker_id"],
                            None,
                            None,
                            "coordinator_restart",
                        )
                connection.commit()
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
                count = connection.execute("SELECT COUNT(*) FROM workers").fetchone()[0]
                if count >= self.max_workers:
                    raise WorkerCapacityError("Maximum registered worker count reached")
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
                previous = connection.execute(
                    "SELECT status FROM workers WHERE worker_id = ?", (worker_id,)
                ).fetchone()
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
                if (
                    row is not None
                    and previous is not None
                    and previous["status"] == WorkerStatus.OFFLINE.value
                ):
                    self._insert_audit(
                        connection,
                        seen_at,
                        "worker_online",
                        worker_id,
                        None,
                        None,
                        None,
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
                            (
                                WorkerStatus.OFFLINE.value,
                                worker_id,
                                WorkerStatus.ONLINE.value,
                            )
                            for worker_id in worker_ids
                        ],
                    )
                    event_time = datetime.now(timezone.utc)
                    for worker_id in worker_ids:
                        self._insert_audit(
                            connection,
                            event_time,
                            "worker_offline",
                            worker_id,
                            None,
                            None,
                            "heartbeat_timeout",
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

    def create_enrollment_token(
        self,
        token_hash: str,
        expected_worker_id: str | None,
        created_at: datetime,
        expires_at: datetime,
    ) -> None:
        with self._connection() as connection:
            connection.execute(
                """INSERT INTO enrollment_tokens
                   (token_hash, expected_worker_id, created_at, expires_at)
                   VALUES (?, ?, ?, ?)""",
                (
                    token_hash,
                    expected_worker_id,
                    _format_timestamp(created_at),
                    _format_timestamp(expires_at),
                ),
            )

    def consume_enrollment_token(
        self,
        token_hash: str,
        worker: Worker,
        worker_credential_hash: str,
        now: datetime,
    ) -> str | None:
        with self._connection() as connection:
            try:
                connection.execute("BEGIN IMMEDIATE")
                token = connection.execute(
                    "SELECT * FROM enrollment_tokens WHERE token_hash = ?",
                    (token_hash,),
                ).fetchone()
                if token is None or token["used_at"] is not None:
                    connection.rollback()
                    return "invalid"
                if token["expires_at"] <= _format_timestamp(now):
                    connection.rollback()
                    return "expired"
                expected_id = token["expected_worker_id"]
                if expected_id is not None and expected_id != worker.worker_id:
                    connection.rollback()
                    return "identity_mismatch"
                active = connection.execute(
                    """SELECT 1 FROM worker_credentials
                       WHERE worker_id = ? AND revoked_at IS NULL""",
                    (worker.worker_id,),
                ).fetchone()
                if active is not None:
                    connection.rollback()
                    return "already_enrolled"

                existing = connection.execute(
                    "SELECT registered_at FROM workers WHERE worker_id = ?",
                    (worker.worker_id,),
                ).fetchone()
                if existing is None:
                    count = connection.execute(
                        "SELECT COUNT(*) FROM workers"
                    ).fetchone()[0]
                    if count >= self.max_workers:
                        connection.rollback()
                        return "capacity"
                if existing is None:
                    connection.execute(
                        """INSERT INTO workers (
                            worker_id, display_name, simulated, hardware_json,
                            tags_json, limits_json, agent_version, status,
                            metrics_json, accepting_tasks, registered_at, last_seen_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                        self._worker_values(worker),
                    )
                else:
                    connection.execute(
                        """UPDATE workers SET
                            display_name = ?, simulated = ?, hardware_json = ?,
                            tags_json = ?, limits_json = ?, agent_version = ?,
                            status = ?, metrics_json = NULL, accepting_tasks = ?,
                            last_seen_at = ? WHERE worker_id = ?""",
                        (
                            worker.display_name,
                            int(worker.simulated),
                            worker.hardware.model_dump_json(),
                            json.dumps(worker.tags, separators=(",", ":")),
                            worker.limits.model_dump_json(),
                            worker.agent_version,
                            WorkerStatus.ONLINE.value,
                            int(worker.accepting_tasks),
                            _format_timestamp(now),
                            worker.worker_id,
                        ),
                    )
                consumed = connection.execute(
                    """UPDATE enrollment_tokens
                       SET used_at = ?, used_by_worker_id = ?
                       WHERE token_hash = ? AND used_at IS NULL AND expires_at > ?
                         AND (expected_worker_id IS NULL OR expected_worker_id = ?)""",
                    (
                        _format_timestamp(now),
                        worker.worker_id,
                        token_hash,
                        _format_timestamp(now),
                        worker.worker_id,
                    ),
                )
                if consumed.rowcount != 1:
                    connection.rollback()
                    return "invalid"
                connection.execute(
                    """INSERT INTO worker_credentials
                       (credential_hash, worker_id, created_at)
                       VALUES (?, ?, ?)""",
                    (worker_credential_hash, worker.worker_id, _format_timestamp(now)),
                )
                self._insert_audit(
                    connection,
                    now,
                    "worker_enrolled",
                    worker.worker_id,
                    None,
                    None,
                    None,
                )
                connection.commit()
            except Exception:
                connection.rollback()
                raise
        return None

    def authenticate_worker(self, credential_hash: str) -> str | None:
        with self._connection() as connection:
            row = connection.execute(
                """SELECT worker_id FROM worker_credentials
                   WHERE credential_hash = ? AND revoked_at IS NULL""",
                (credential_hash,),
            ).fetchone()
            return row["worker_id"] if row is not None else None

    def create_admin_credential(
        self,
        credential_hash: str,
        created_at: datetime,
        *,
        replacing_hash: str | None = None,
    ) -> bool:
        with self._connection() as connection:
            try:
                connection.execute("BEGIN IMMEDIATE")
                if replacing_hash is None:
                    active = connection.execute(
                        "SELECT 1 FROM admin_credentials WHERE revoked_at IS NULL"
                    ).fetchone()
                    if active is not None:
                        connection.rollback()
                        return False
                else:
                    revoked = connection.execute(
                        """UPDATE admin_credentials SET revoked_at = ?
                           WHERE credential_hash = ? AND revoked_at IS NULL""",
                        (_format_timestamp(created_at), replacing_hash),
                    )
                    if revoked.rowcount != 1:
                        connection.rollback()
                        return False
                connection.execute(
                    """INSERT INTO admin_credentials
                       (credential_hash, created_at) VALUES (?, ?)""",
                    (credential_hash, _format_timestamp(created_at)),
                )
                self._insert_audit(
                    connection,
                    created_at,
                    "admin_credential_rotated"
                    if replacing_hash is not None
                    else "admin_credential_created",
                    None,
                    None,
                    None,
                    None,
                )
                connection.commit()
            except Exception:
                connection.rollback()
                raise
        return True

    def authenticate_admin(self, credential_hash: str) -> bool:
        with self._connection() as connection:
            return (
                connection.execute(
                    """SELECT 1 FROM admin_credentials
                   WHERE credential_hash = ? AND revoked_at IS NULL""",
                    (credential_hash,),
                ).fetchone()
                is not None
            )

    def revoke_worker_credential(self, worker_id: str, now: datetime) -> bool:
        with self._connection() as connection:
            try:
                connection.execute("BEGIN IMMEDIATE")
                updated = connection.execute(
                    """UPDATE worker_credentials SET revoked_at = ?
                       WHERE worker_id = ? AND revoked_at IS NULL""",
                    (_format_timestamp(now), worker_id),
                )
                if updated.rowcount:
                    connection.execute(
                        "UPDATE workers SET status = ? WHERE worker_id = ?",
                        (WorkerStatus.OFFLINE.value, worker_id),
                    )
                    self._insert_audit(
                        connection,
                        now,
                        "worker_credential_revoked",
                        worker_id,
                        None,
                        None,
                        None,
                    )
                connection.commit()
            except Exception:
                connection.rollback()
                raise
            return updated.rowcount > 0

    def append_audit_event(
        self,
        occurred_at: datetime,
        event_type: str,
        worker_id: str | None,
        remote_address: str | None,
        request_id: str | None,
        reason_code: str | None,
    ) -> None:
        with self._connection() as connection:
            self._insert_audit(
                connection,
                occurred_at,
                event_type,
                worker_id,
                remote_address,
                request_id,
                reason_code,
            )
            connection.execute(
                """DELETE FROM audit_log WHERE audit_id NOT IN
                   (SELECT audit_id FROM audit_log ORDER BY audit_id DESC LIMIT 10000)"""
            )

    def list_audit_events(self, limit: int) -> list[dict[str, str | None]]:
        with self._connection() as connection:
            rows = connection.execute(
                """SELECT occurred_at, event_type, worker_id, remote_address,
                          request_id, reason_code FROM audit_log
                   ORDER BY audit_id DESC LIMIT ?""",
                (limit,),
            ).fetchall()
            return [dict(row) for row in rows]

    @staticmethod
    def _insert_audit(
        connection: sqlite3.Connection,
        occurred_at: datetime,
        event_type: str,
        worker_id: str | None,
        remote_address: str | None,
        request_id: str | None,
        reason_code: str | None,
    ) -> None:
        connection.execute(
            """INSERT INTO audit_log
               (occurred_at, event_type, worker_id, remote_address, request_id, reason_code)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (
                _format_timestamp(occurred_at),
                event_type,
                worker_id,
                remote_address,
                request_id,
                reason_code,
            ),
        )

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
            metrics_data = (
                json.loads(row["metrics_json"]) if row["metrics_json"] else None
            )
            if metrics_data is not None:
                metrics_data["sampled_at"] = _parse_timestamp(
                    metrics_data["sampled_at"]
                )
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
        except (
            ValueError,
            KeyError,
            TypeError,
            ValidationError,
            json.JSONDecodeError,
        ) as exc:
            raise RuntimeError("Persisted worker record is invalid") from exc
