"""Versioned SQLite schema migrations for the Coordinator."""

from __future__ import annotations

import sqlite3

SCHEMA_VERSION = 1


def apply_migrations(connection: sqlite3.Connection, *, applied_at: str) -> None:
    """Apply every supported migration atomically or roll the batch back."""
    connection.execute("BEGIN IMMEDIATE")
    try:
        connection.execute(
            """CREATE TABLE IF NOT EXISTS schema_migrations (
                version INTEGER PRIMARY KEY,
                applied_at TEXT NOT NULL
            )"""
        )
        versions = {
            row[0]
            for row in connection.execute(
                "SELECT version FROM schema_migrations"
            ).fetchall()
        }
        if any(version > SCHEMA_VERSION for version in versions):
            raise RuntimeError("Database schema is newer than this Coordinator")
        if 1 not in versions:
            connection.execute(
                """CREATE TABLE workers (
                    insertion_order INTEGER PRIMARY KEY AUTOINCREMENT,
                    worker_id TEXT NOT NULL UNIQUE,
                    display_name TEXT NOT NULL,
                    simulated INTEGER NOT NULL CHECK (simulated IN (0, 1)),
                    hardware_json TEXT NOT NULL CHECK (json_valid(hardware_json)),
                    tags_json TEXT NOT NULL CHECK (json_valid(tags_json)),
                    limits_json TEXT NOT NULL CHECK (json_valid(limits_json)),
                    agent_version TEXT,
                    status TEXT NOT NULL CHECK (status IN ('online', 'offline')),
                    metrics_json TEXT CHECK (metrics_json IS NULL OR json_valid(metrics_json)),
                    accepting_tasks INTEGER NOT NULL CHECK (accepting_tasks IN (0, 1)),
                    registered_at TEXT NOT NULL,
                    last_seen_at TEXT NOT NULL
                )"""
            )
            connection.execute(
                "CREATE INDEX workers_status_last_seen_idx "
                "ON workers(status, last_seen_at)"
            )
            connection.execute(
                "INSERT INTO schema_migrations(version, applied_at) VALUES (?, ?)",
                (1, applied_at),
            )
        connection.commit()
    except Exception:
        connection.rollback()
        raise
