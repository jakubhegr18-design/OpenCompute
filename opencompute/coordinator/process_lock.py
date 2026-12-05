"""A cross-platform, OS-released lock for a Coordinator database path."""

from __future__ import annotations

import os
from pathlib import Path
from typing import IO


class CoordinatorAlreadyRunningError(RuntimeError):
    """Raised when another Coordinator owns the database lock."""


class CoordinatorProcessLock:
    """Hold an exclusive lock file for the lifetime of one Coordinator."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self._file: IO[bytes] | None = None

    def acquire(self) -> None:
        if self._file is not None:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        file = self.path.open("a+b")
        try:
            if os.name == "nt":
                import msvcrt

                file.seek(0)
                if self.path.stat().st_size == 0:
                    file.write(b"\0")
                    file.flush()
                file.seek(0)
                try:
                    msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
                except OSError as exc:
                    raise CoordinatorAlreadyRunningError(
                        "Another Coordinator already holds the database lock"
                    ) from exc
            else:
                import fcntl

                try:
                    fcntl.flock(file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                except OSError as exc:
                    raise CoordinatorAlreadyRunningError(
                        "Another Coordinator already holds the database lock"
                    ) from exc
            self._file = file
        except Exception:
            file.close()
            raise

    def release(self) -> None:
        file, self._file = self._file, None
        if file is None:
            return
        try:
            if os.name == "nt":
                import msvcrt

                file.seek(0)
                msvcrt.locking(file.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl

                fcntl.flock(file.fileno(), fcntl.LOCK_UN)
        finally:
            file.close()

    def __enter__(self) -> CoordinatorProcessLock:
        self.acquire()
        return self

    def __exit__(self, *_: object) -> None:
        self.release()
