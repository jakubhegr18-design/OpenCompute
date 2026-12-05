"""Offline administrative bootstrap for the Coordinator's first admin token."""

from __future__ import annotations

import argparse
from collections.abc import Sequence
from datetime import datetime, timezone

from .config import Settings
from .security import TokenType, create_token, hash_token
from .sqlite_store import SQLiteWorkerStore


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m opencompute.coordinator.security_cli"
    )
    parser.add_argument("command", choices=["bootstrap-admin"])
    parser.add_argument("--database-path")
    args = parser.parse_args(argv)

    settings = (
        Settings(database_path=args.database_path) if args.database_path else Settings()
    )
    store = SQLiteWorkerStore(
        settings.database_path,
        busy_timeout_seconds=settings.database_busy_timeout_seconds,
    )
    try:
        store.initialize()
        credential = create_token(TokenType.ADMIN)
        if not store.create_admin_credential(
            hash_token(credential), datetime.now(timezone.utc)
        ):
            print("An active admin credential already exists; refusing to replace it.")
            return 1
        print("Admin credential (shown once; store it in a password manager):")
        print(credential)
        return 0
    finally:
        store.close()


if __name__ == "__main__":
    raise SystemExit(main())
