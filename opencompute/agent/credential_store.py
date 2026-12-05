"""Private, atomic storage for the Worker Agent's bearer credential."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

from ..coordinator.database_security import (
    DatabasePermissionsError,
    secure_private_directory,
    secure_private_file,
)
from ..coordinator.security import TokenType, parse_bearer_header


class CredentialFileError(RuntimeError):
    """The agent credential cannot be read or safely protected."""


def default_credential_path(worker_id: str) -> Path:
    """Return a per-user state path that is separate from the project tree."""
    if os.name == "nt":
        root = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData/Local"))
        return root / "OpenCompute" / "Agent" / f"{worker_id}.token"
    root = Path(os.environ.get("XDG_STATE_HOME", Path.home() / ".local/state"))
    return root / "opencompute" / "agent" / f"{worker_id}.token"


class WorkerCredentialStore:
    """Read and atomically replace one worker token with private permissions."""

    def __init__(self, path: Path) -> None:
        self.path = Path(path)

    def load(self) -> str | None:
        if self.path.is_symlink():
            raise CredentialFileError("Worker credential path cannot be a symlink")
        if not self.path.exists():
            return None
        try:
            secure_private_directory(self.path.parent)
            secure_private_file(self.path)
            token = self.path.read_text(encoding="ascii").strip()
        except (OSError, UnicodeError, DatabasePermissionsError) as exc:
            raise CredentialFileError(
                f"Could not safely read the worker credential file '{self.path}'"
            ) from exc
        parsed = parse_bearer_header(f"Bearer {token}")
        if parsed is None or parsed[0] is not TokenType.WORKER:
            raise CredentialFileError(
                f"Worker credential file '{self.path}' is malformed; re-enroll deliberately"
            )
        return token

    def save(self, token: str) -> None:
        parsed = parse_bearer_header(f"Bearer {token}")
        if parsed is None or parsed[0] is not TokenType.WORKER:
            raise CredentialFileError(
                "Coordinator returned an invalid worker credential"
            )
        temporary_path: Path | None = None
        try:
            secure_private_directory(self.path.parent)
            if self.path.is_symlink():
                raise CredentialFileError("Worker credential path cannot be a symlink")
            descriptor, temporary_name = tempfile.mkstemp(
                prefix=f".{self.path.name}.", suffix=".tmp", dir=self.path.parent
            )
            temporary_path = Path(temporary_name)
            if os.name != "nt":
                os.chmod(temporary_path, 0o600)
            with os.fdopen(descriptor, "w", encoding="ascii", newline="\n") as stream:
                stream.write(token + "\n")
                stream.flush()
                os.fsync(stream.fileno())
            secure_private_file(temporary_path)
            os.replace(temporary_path, self.path)
            temporary_path = None
            secure_private_file(self.path)
        except (OSError, DatabasePermissionsError) as exc:
            raise CredentialFileError(
                f"Could not safely store the worker credential file '{self.path}'"
            ) from exc
        finally:
            if temporary_path is not None:
                try:
                    temporary_path.unlink(missing_ok=True)
                except OSError:
                    pass
