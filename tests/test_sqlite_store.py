"""Tests for the persistent SQLite worker store."""

from __future__ import annotations

import json
import sqlite3
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from opencompute.coordinator.models import (
    HardwareInfo,
    Worker,
    WorkerMetrics,
    WorkerRegistration,
    WorkerStatus,
)
from opencompute.coordinator.security import TokenType, create_token, hash_token
from opencompute.coordinator.process_lock import (
    CoordinatorAlreadyRunningError,
    CoordinatorProcessLock,
)
from opencompute.coordinator.sqlite_store import SQLiteWorkerStore
from opencompute.coordinator.store import DuplicateWorkerError, WorkerCapacityError
import opencompute.coordinator.sqlite_store as sqlite_store_module


@pytest.fixture(autouse=True)
def use_test_directory_permissions(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep SQLite unit tests focused on storage, not host ACL provisioning."""
    monkeypatch.setattr(
        sqlite_store_module,
        "secure_database_directory",
        lambda directory, database_path: None,
    )
    monkeypatch.setattr(sqlite_store_module, "secure_database_file", lambda path: None)


def make_registration(worker_id: str) -> WorkerRegistration:
    return WorkerRegistration(
        worker_id=worker_id,
        display_name=worker_id,
        simulated=False,
        hardware=HardwareInfo(
            cpu_model="Test CPU",
            physical_cores=4,
            logical_cores=8,
            total_ram_mb=8192,
        ),
        tags=["cpu"],
    )


def make_worker(store: SQLiteWorkerStore, worker_id: str):
    worker = store.get(worker_id)
    assert worker is not None
    return worker


def test_persists_workers_metrics_and_order_across_reopen(tmp_path: Path) -> None:
    path = tmp_path / "coordinator.sqlite3"
    store = SQLiteWorkerStore(path)
    store.initialize()
    first = make_registration("worker-a")
    second = make_registration("worker-b")
    from opencompute.coordinator.registry import WorkerRegistry

    registry = WorkerRegistry(store)
    registered_a = registry.register(first)
    registered_b = registry.register(second)
    timestamp = datetime(2026, 1, 1, 13, 0, 0, 123456, tzinfo=timezone.utc)
    metrics = WorkerMetrics(cpu_percent=32.5, sampled_at=timestamp)
    store.record_heartbeat("worker-a", timestamp, metrics=metrics, accepting_tasks=True)
    store.close()

    reopened = SQLiteWorkerStore(path)
    reopened.initialize()
    workers = reopened.list()
    assert [worker.worker_id for worker in workers] == ["worker-a", "worker-b"]
    assert workers[0].status is WorkerStatus.OFFLINE
    assert workers[0].registered_at == registered_a.registered_at
    assert workers[1].registered_at == registered_b.registered_at
    assert workers[0].metrics == metrics
    assert workers[0].last_seen_at == timestamp
    reopened.record_heartbeat("worker-a", timestamp + timedelta(seconds=1))
    assert make_worker(reopened, "worker-a").status is WorkerStatus.ONLINE
    reopened.close()


def test_duplicate_registration_and_missing_worker_behavior(tmp_path: Path) -> None:
    store = SQLiteWorkerStore(tmp_path / "coordinator.sqlite3")
    store.initialize()
    from opencompute.coordinator.registry import WorkerRegistry

    registry = WorkerRegistry(store)
    registry.register(make_registration("worker-a"))
    with pytest.raises(DuplicateWorkerError):
        registry.register(make_registration("worker-a"))
    assert store.get("missing") is None
    assert store.record_heartbeat("missing", datetime.now(timezone.utc)) is None
    store.close()


def test_maximum_worker_count_is_enforced_atomically(tmp_path: Path) -> None:
    store = SQLiteWorkerStore(tmp_path / "coordinator.sqlite3", max_workers=1)
    store.initialize()
    from opencompute.coordinator.registry import WorkerRegistry

    registry = WorkerRegistry(store)
    registry.register(make_registration("worker-a"))
    with pytest.raises(WorkerCapacityError):
        registry.register(make_registration("worker-b"))
    assert [worker.worker_id for worker in store.list()] == ["worker-a"]
    store.close()


def test_stale_query_uses_canonical_utc_and_exact_cutoff(tmp_path: Path) -> None:
    path = tmp_path / "coordinator.sqlite3"
    store = SQLiteWorkerStore(path)
    store.initialize()
    from opencompute.coordinator.registry import WorkerRegistry

    registry = WorkerRegistry(store)
    now = datetime(2026, 1, 1, 12, 0, 0, 123456, tzinfo=timezone.utc)
    registry.register(make_registration("worker-a"), now=now)
    with sqlite3.connect(path) as connection:
        saved = connection.execute(
            "SELECT registered_at, last_seen_at FROM workers WHERE worker_id = ?",
            ("worker-a",),
        ).fetchone()
    assert saved == (
        "2026-01-01T12:00:00.123456Z",
        "2026-01-01T12:00:00.123456Z",
    )
    assert store.mark_stale_offline(now - timedelta(microseconds=1)) == []
    offset_cutoff = now.astimezone(timezone(timedelta(hours=2)))
    stale = store.mark_stale_offline(offset_cutoff)
    assert [worker.worker_id for worker in stale] == ["worker-a"]
    store.close()


def test_every_connection_enables_foreign_keys_and_wal(tmp_path: Path) -> None:
    store = SQLiteWorkerStore(tmp_path / "coordinator.sqlite3")
    store.initialize()
    with store._connection() as connection:
        assert connection.execute("PRAGMA foreign_keys").fetchone()[0] == 1
        assert connection.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    store.close()


def test_concurrent_heartbeats_and_sweeps_preserve_online_state(
    tmp_path: Path,
) -> None:
    store = SQLiteWorkerStore(tmp_path / "coordinator.sqlite3")
    store.initialize()
    from opencompute.coordinator.registry import WorkerRegistry

    now = datetime(2026, 1, 1, tzinfo=timezone.utc)
    registry = WorkerRegistry(store, heartbeat_timeout=timedelta(seconds=1))
    registry.register(make_registration("worker-a"), now=now)

    def heartbeat() -> None:
        registry.heartbeat("worker-a", now=now + timedelta(seconds=2))

    def sweep() -> None:
        registry.mark_stale_workers_offline(now=now + timedelta(seconds=2))

    with ThreadPoolExecutor(max_workers=8) as executor:
        futures = [executor.submit(heartbeat) for _ in range(20)]
        futures += [executor.submit(sweep) for _ in range(20)]
        for future in futures:
            future.result()
    worker = store.get("worker-a")
    assert worker is not None
    assert worker.status is WorkerStatus.ONLINE
    assert worker.last_seen_at == now + timedelta(seconds=2)
    store.close()


def test_migration_version_is_applied_once(tmp_path: Path) -> None:
    path = tmp_path / "coordinator.sqlite3"
    for _ in range(2):
        store = SQLiteWorkerStore(path)
        store.initialize()
        with store._connection() as connection:
            versions = connection.execute(
                "SELECT version FROM schema_migrations ORDER BY version"
            ).fetchall()
        assert [row[0] for row in versions] == [1, 2]
        store.close()


def test_credentials_enrollment_and_revocation_persist_as_hashes(
    tmp_path: Path,
) -> None:
    path = tmp_path / "coordinator.sqlite3"
    store = SQLiteWorkerStore(path)
    store.initialize()
    now = datetime.now(timezone.utc)
    admin = create_token(TokenType.ADMIN)
    assert store.create_admin_credential(hash_token(admin), now)
    assert not store.create_admin_credential(
        hash_token(create_token(TokenType.ADMIN)), now
    )
    assert store.authenticate_admin(hash_token(admin))

    enrollment = create_token(TokenType.ENROLLMENT)
    registration = make_registration("secured-worker")
    worker = Worker(
        **registration.model_dump(),
        status=WorkerStatus.ONLINE,
        registered_at=now,
        last_seen_at=now,
    )
    store.create_enrollment_token(
        hash_token(enrollment), registration.worker_id, now, now + timedelta(minutes=15)
    )
    credential = create_token(TokenType.WORKER)
    assert (
        store.consume_enrollment_token(
            hash_token(enrollment), worker, hash_token(credential), now
        )
        is None
    )
    assert store.authenticate_worker(hash_token(credential)) == "secured-worker"
    assert (
        store.consume_enrollment_token(
            hash_token(enrollment),
            worker,
            hash_token(create_token(TokenType.WORKER)),
            now,
        )
        == "invalid"
    )

    with store._connection() as connection:
        saved = connection.execute(
            "SELECT credential_hash FROM worker_credentials"
        ).fetchone()[0]
        saved_enrollment = connection.execute(
            "SELECT token_hash FROM enrollment_tokens"
        ).fetchone()[0]
        saved_admin = connection.execute(
            "SELECT credential_hash FROM admin_credentials"
        ).fetchone()[0]
    assert saved == hash_token(credential)
    assert saved_enrollment == hash_token(enrollment)
    assert saved_admin == hash_token(admin)
    assert credential not in {saved, saved_enrollment, saved_admin}
    assert store.revoke_worker_credential("secured-worker", now + timedelta(seconds=1))
    assert store.authenticate_worker(hash_token(credential)) is None
    assert make_worker(store, "secured-worker").status is WorkerStatus.OFFLINE
    store.close()


def test_concurrent_enrollment_consumes_a_token_once(tmp_path: Path) -> None:
    path = tmp_path / "coordinator.sqlite3"
    store = SQLiteWorkerStore(path)
    store.initialize()
    now = datetime.now(timezone.utc)
    registration = make_registration("concurrent-worker")
    worker = Worker(
        **registration.model_dump(),
        status=WorkerStatus.ONLINE,
        registered_at=now,
        last_seen_at=now,
    )
    enrollment = create_token(TokenType.ENROLLMENT)
    store.create_enrollment_token(
        hash_token(enrollment), registration.worker_id, now, now + timedelta(minutes=15)
    )
    credentials = [
        create_token(TokenType.WORKER),
        create_token(TokenType.WORKER),
    ]

    def consume(token: str) -> str | None:
        return store.consume_enrollment_token(
            hash_token(enrollment), worker, hash_token(token), now
        )

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(consume, credentials))
    assert results.count(None) == 1
    assert results.count("invalid") == 1
    assert len(store.list()) == 1
    store.close()


def test_busy_timeout_is_bounded_and_write_rolls_back(tmp_path: Path) -> None:
    path = tmp_path / "coordinator.sqlite3"
    store = SQLiteWorkerStore(path, busy_timeout_seconds=0.1)
    store.initialize()
    from opencompute.coordinator.registry import WorkerRegistry

    now = datetime(2026, 1, 1, tzinfo=timezone.utc)
    WorkerRegistry(store).register(make_registration("worker-a"), now=now)
    blocker = sqlite3.connect(path, isolation_level=None)
    blocker.execute("BEGIN IMMEDIATE")
    try:
        started = datetime.now(timezone.utc)
        with pytest.raises(sqlite3.OperationalError, match="locked"):
            store.record_heartbeat("worker-a", now + timedelta(seconds=1))
        elapsed = (datetime.now(timezone.utc) - started).total_seconds()
        assert 0.05 <= elapsed < 2
    finally:
        blocker.rollback()
        blocker.close()
    assert make_worker(store, "worker-a").last_seen_at == now
    store.close()


def test_unknown_future_schema_fails_closed(tmp_path: Path) -> None:
    path = tmp_path / "coordinator.sqlite3"
    connection = sqlite3.connect(path)
    connection.execute("PRAGMA journal_mode=WAL")
    connection.execute(
        "CREATE TABLE schema_migrations (version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)"
    )
    connection.execute("INSERT INTO schema_migrations VALUES (999, 'future')")
    connection.commit()
    connection.close()

    store = SQLiteWorkerStore(path)
    with pytest.raises(RuntimeError, match="newer"):
        store.initialize()
    with pytest.raises(RuntimeError, match="initialize"):
        store.list()


def test_lock_rejects_second_coordinator_and_releases_on_close(tmp_path: Path) -> None:
    path = tmp_path / "coordinator.lock"
    first = CoordinatorProcessLock(path)
    second = CoordinatorProcessLock(path)
    first.acquire()
    with pytest.raises(CoordinatorAlreadyRunningError):
        second.acquire()
    first.release()
    second.acquire()
    second.release()


def test_process_lock_released_after_abnormal_process_exit(tmp_path: Path) -> None:
    path = tmp_path / "coordinator.lock"
    code = (
        "import sys, time; from pathlib import Path; "
        "from opencompute.coordinator.process_lock import CoordinatorProcessLock; "
        "lock = CoordinatorProcessLock(Path(sys.argv[1])); lock.acquire(); "
        "print('locked', flush=True); time.sleep(30)"
    )
    child = subprocess.Popen(
        [sys.executable, "-c", code, str(path)],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        assert child.stdout is not None
        assert child.stdout.readline().strip() == "locked"
        with pytest.raises(CoordinatorAlreadyRunningError):
            CoordinatorProcessLock(path).acquire()
    finally:
        child.kill()
        child.wait(timeout=10)
    lock = CoordinatorProcessLock(path)
    lock.acquire()
    lock.release()


def test_worker_json_is_not_silently_trusted_after_corruption(tmp_path: Path) -> None:
    path = tmp_path / "coordinator.sqlite3"
    store = SQLiteWorkerStore(path)
    store.initialize()
    from opencompute.coordinator.registry import WorkerRegistry

    WorkerRegistry(store).register(make_registration("worker-a"))
    with store._connection() as connection:
        connection.execute(
            "UPDATE workers SET hardware_json = ? WHERE worker_id = ?",
            (json.dumps({"unexpected": True}), "worker-a"),
        )
    store.close()
    reopened = SQLiteWorkerStore(path)
    with pytest.raises(RuntimeError, match="invalid"):
        reopened.initialize()
