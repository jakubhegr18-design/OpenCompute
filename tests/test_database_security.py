"""Platform-specific checks for private Coordinator database permissions."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from opencompute.coordinator.database_security import (
    DatabasePermissionsError,
    secure_database_directory,
    secure_database_file,
)


@pytest.mark.skipif(os.name != "nt", reason="Windows ACL behavior")
def test_windows_acl_is_applied_and_verified(tmp_path: Path) -> None:
    directory = tmp_path / "private-coordinator-data"
    directory.mkdir()
    database = directory / "coordinator.sqlite3"

    secure_database_directory(directory, database)
    database.touch()
    secure_database_file(database)


@pytest.mark.skipif(os.name != "nt", reason="Windows ACL behavior")
def test_windows_acl_verification_fails_closed_for_invalid_path(
    tmp_path: Path,
) -> None:
    # A missing target must not be accepted as a successfully protected file.
    with pytest.raises(DatabasePermissionsError):
        secure_database_file(tmp_path / "missing.sqlite3")
