"""Bounded, protected local buffer for metrics collected while offline."""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

from pydantic import ValidationError

from ..coordinator.database_security import (
    DatabasePermissionsError,
    secure_private_directory,
    secure_private_file,
)
from ..coordinator.models import WorkerMetrics


class OfflineBufferError(RuntimeError):
    """The local offline buffer could not be safely read or written."""


def default_buffer_path(worker_id: str) -> Path:
    """Return a private per-user path for one worker's bounded metric buffer."""
    if os.name == "nt":
        root = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData/Local"))
        return root / "OpenCompute" / "Agent" / f"{worker_id}.metrics.json"
    root = Path(os.environ.get("XDG_STATE_HOME", Path.home() / ".local/state"))
    return root / "opencompute" / "agent" / f"{worker_id}.metrics.json"


class OfflineMetricBuffer:
    """Persist a bounded FIFO of samples without storing credentials."""

    def __init__(self, path: Path, *, max_samples: int = 256) -> None:
        if max_samples < 1:
            raise ValueError("max_samples must be positive")
        self.path = Path(path)
        self.max_samples = max_samples

    def load(self) -> list[WorkerMetrics]:
        if self.path.is_symlink():
            raise OfflineBufferError("Offline buffer path cannot be a symlink")
        if not self.path.exists():
            return []
        try:
            secure_private_directory(self.path.parent)
            secure_private_file(self.path)
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(raw, list):
                raise ValueError("buffer must contain a JSON list")
            return [WorkerMetrics.model_validate(item) for item in raw][
                -self.max_samples :
            ]
        except (
            OSError,
            UnicodeError,
            ValueError,
            TypeError,
            ValidationError,
            DatabasePermissionsError,
        ) as exc:
            raise OfflineBufferError(
                f"Could not safely read the offline buffer '{self.path}'"
            ) from exc

    def save(self, samples: list[WorkerMetrics]) -> None:
        bounded = samples[-self.max_samples :]
        temporary_path: Path | None = None
        try:
            secure_private_directory(self.path.parent)
            if self.path.is_symlink():
                raise OfflineBufferError("Offline buffer path cannot be a symlink")
            descriptor, temporary_name = tempfile.mkstemp(
                prefix=f".{self.path.name}.", suffix=".tmp", dir=self.path.parent
            )
            temporary_path = Path(temporary_name)
            if os.name != "nt":
                os.chmod(temporary_path, 0o600)
            with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as stream:
                json.dump(
                    [sample.model_dump(mode="json") for sample in bounded],
                    stream,
                    separators=(",", ":"),
                )
                stream.flush()
                os.fsync(stream.fileno())
            secure_private_file(temporary_path)
            os.replace(temporary_path, self.path)
            temporary_path = None
            secure_private_file(self.path)
        except (OSError, TypeError, ValueError, DatabasePermissionsError) as exc:
            raise OfflineBufferError(
                f"Could not safely write the offline buffer '{self.path}'"
            ) from exc
        finally:
            if temporary_path is not None:
                try:
                    temporary_path.unlink(missing_ok=True)
                except OSError:
                    pass
