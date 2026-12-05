"""Restrict the Coordinator database directory and SQLite sidecars."""

from __future__ import annotations

import base64
import json
import os
import subprocess
from pathlib import Path


class DatabasePermissionsError(RuntimeError):
    """Raised when private database permissions cannot be established."""


def secure_private_directory(directory: Path) -> None:
    """Restrict a dedicated per-user directory on POSIX and Windows."""
    if directory.is_symlink():
        raise DatabasePermissionsError("Private directory cannot be a symlink")
    directory.mkdir(parents=True, exist_ok=True)
    if os.name == "nt":
        _secure_windows_path(directory, is_directory=True)
    else:
        if directory.stat().st_uid != os.getuid():
            raise DatabasePermissionsError(
                "Private directory must be owned by the current account"
            )
        directory.chmod(0o700)


def secure_private_file(path: Path) -> None:
    """Restrict an existing per-user file and verify its ownership/ACL."""
    if path.is_symlink() or not path.is_file():
        raise DatabasePermissionsError("Private file must be a regular file")
    if os.name == "nt":
        _secure_windows_path(path, is_directory=False)
    else:
        if path.stat().st_uid != os.getuid():
            raise DatabasePermissionsError(
                "Private file must be owned by the current account"
            )
        path.chmod(0o600)


def secure_database_directory(directory: Path, database_path: Path) -> None:
    """Create and protect the managed data directory and existing files."""
    if directory.is_symlink():
        raise DatabasePermissionsError("Database directory cannot be a symlink")
    directory.mkdir(parents=True, exist_ok=True)
    allowed_names = {
        database_path.name,
        database_path.name + "-wal",
        database_path.name + "-shm",
        database_path.name + ".lock",
    }
    unexpected = [
        entry.name for entry in directory.iterdir() if entry.name not in allowed_names
    ]
    if unexpected:
        raise DatabasePermissionsError(
            "Database path must use a dedicated directory; unexpected entries: "
            + ", ".join(sorted(unexpected))
        )
    for path in (
        database_path,
        database_path.with_name(database_path.name + "-wal"),
        database_path.with_name(database_path.name + "-shm"),
        database_path.with_name(database_path.name + ".lock"),
    ):
        if path.is_symlink():
            raise DatabasePermissionsError("Database files cannot be symlinks")
    if os.name == "nt":
        _secure_windows_path(directory, is_directory=True)
        for path in (
            database_path,
            database_path.with_name(database_path.name + "-wal"),
            database_path.with_name(database_path.name + "-shm"),
            database_path.with_name(database_path.name + ".lock"),
        ):
            if path.exists():
                _secure_windows_path(path, is_directory=False)
    else:
        if directory.stat().st_uid != os.getuid():
            raise DatabasePermissionsError(
                "Database directory must be owned by the Coordinator account"
            )
        directory.chmod(0o700)
        for path in (
            database_path,
            database_path.with_name(database_path.name + "-wal"),
            database_path.with_name(database_path.name + "-shm"),
            database_path.with_name(database_path.name + ".lock"),
        ):
            if path.exists():
                if path.stat().st_uid != os.getuid():
                    raise DatabasePermissionsError(
                        f"Database file must be owned by the Coordinator account: {path.name}"
                    )
                path.chmod(0o600)


def secure_database_file(path: Path) -> None:
    """Protect a newly created database or sidecar after creation."""
    if os.name == "nt":
        _secure_windows_path(path, is_directory=False)
    else:
        if path.stat().st_uid != os.getuid():
            raise DatabasePermissionsError(
                "Database files must be owned by the Coordinator account"
            )
        path.chmod(0o600)


def _secure_windows_path(path: Path, *, is_directory: bool) -> None:
    """Set and verify a protected DACL using inbox icacls/PowerShell."""
    # Encode the script so paths are passed as data rather than interpolated
    # into PowerShell source. ACLs are applied only to paths inside the
    # application-managed Coordinator data directory.
    script = r"""
$ErrorActionPreference = 'Stop'
$p = [System.IO.Path]::GetFullPath($env:OPENCOMPUTE_ACL_TARGET)
$verified = Get-Acl -LiteralPath $p
$entries = @($verified.Access | ForEach-Object {
  [pscustomobject]@{
    Sid = $_.IdentityReference.Translate([System.Security.Principal.SecurityIdentifier]).Value
    Type = $_.AccessControlType.ToString()
    Rights = $_.FileSystemRights.ToString()
    Inherited = $_.IsInherited
    Inheritance = [int]$_.InheritanceFlags
  }
})
ConvertTo-Json -InputObject $entries -Compress
"""
    encoded = base64.b64encode(script.encode("utf-16le")).decode("ascii")
    env = os.environ.copy()
    env["OPENCOMPUTE_ACL_TARGET"] = str(path)
    try:
        sid_script = (
            "[System.Security.Principal.WindowsIdentity]::GetCurrent().User.Value"
        )
        sid_encoded = base64.b64encode(sid_script.encode("utf-16le")).decode("ascii")
        sid_result = subprocess.run(
            [
                "powershell.exe",
                "-NoProfile",
                "-NonInteractive",
                "-EncodedCommand",
                sid_encoded,
            ],
            check=True,
            capture_output=True,
            text=True,
            env=env,
            timeout=15,
        )
        sid = sid_result.stdout.strip()
        grant = f"*{sid}:(OI)(CI)F" if is_directory else f"*{sid}:F"
        subprocess.run(
            ["icacls.exe", str(path), "/inheritance:r", "/grant:r", grant],
            check=True,
            capture_output=True,
            text=True,
            env=env,
            timeout=15,
        )
        if is_directory:
            subprocess.run(
                [
                    "icacls.exe",
                    str(path),
                    "/remove",
                    "*S-1-3-4",
                    "*S-1-5-18",
                    "*S-1-5-32-544",
                ],
                check=True,
                capture_output=True,
                text=True,
                env=env,
                timeout=15,
            )
        result = subprocess.run(
            [
                "powershell.exe",
                "-NoProfile",
                "-NonInteractive",
                "-EncodedCommand",
                encoded,
            ],
            check=True,
            capture_output=True,
            text=True,
            env=env,
            timeout=15,
        )
        entries = json.loads(result.stdout)
        if isinstance(entries, dict):
            entries = [entries]
        allowed_sids = {sid}
        expected_inheritance = 3 if is_directory else 0
        if not entries or {entry["Sid"] for entry in entries} != allowed_sids:
            raise ValueError(f"ACL contains unexpected principals: {entries!r}")
        for entry in entries:
            if (
                entry["Type"] != "Allow"
                or entry["Rights"] != "FullControl"
                or entry["Inherited"] is not False
                or entry["Inheritance"] != expected_inheritance
            ):
                raise ValueError("ACL does not match the required private access rule")
    except (
        OSError,
        subprocess.SubprocessError,
        ValueError,
        KeyError,
        TypeError,
    ) as exc:
        detail = ""
        if isinstance(exc, subprocess.CalledProcessError):
            detail = exc.stderr.strip()
        raise DatabasePermissionsError(
            f"Could not apply or verify private permissions for '{path}': "
            f"{detail or exc}"
        ) from exc
