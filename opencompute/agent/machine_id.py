"""Stable, privacy-conscious default worker identity.

The agent needs an ID that stays the same across restarts but does not expose
the machine name, MAC address or other identifying details in plain text.

The ID is the first 12 hex characters of a SHA-256 digest over a local machine
identifier plus a domain-separation salt. Only the truncated digest is sent to
the Coordinator, so the raw identifier never leaves the machine.

Sources, in order:

1. Windows ``MachineGuid`` from the registry.
2. Linux ``/etc/machine-id`` or ``/var/lib/dbus/machine-id``.
3. Hostname plus the value from ``uuid.getnode()``.

If none can be read, a random ID is returned. That last resort works but is not
stable across restarts, so users should pass ``--worker-id`` explicitly.
"""

from __future__ import annotations

import hashlib
import logging
import platform
import uuid
from pathlib import Path

LOGGER = logging.getLogger(__name__)

ID_PREFIX = "worker-"
ID_HEX_LENGTH = 12
_SALT = b"opencompute-worker-id-v1:"


def generate_worker_id() -> str:
    """Return a stable, non-identifying worker ID for this machine."""
    material = _machine_material()
    if material is None:
        LOGGER.warning(
            "Could not read a stable machine identifier; using a random worker "
            "ID. Pass --worker-id to choose a stable ID instead."
        )
        digest = uuid.uuid4().hex[:ID_HEX_LENGTH]
    else:
        digest = hashlib.sha256(_SALT + material).hexdigest()[:ID_HEX_LENGTH]
    return f"{ID_PREFIX}{digest}"


def _machine_material() -> bytes | None:
    """Return raw machine identity bytes, or ``None`` if unavailable."""
    for read in (_windows_machine_guid, _linux_machine_id, _hostname_and_mac):
        try:
            value = read()
        except Exception:
            LOGGER.warning("Machine identity source failed", exc_info=True)
            continue
        if value:
            return value
    return None


def _windows_machine_guid() -> bytes | None:
    if platform.system() != "Windows":
        return None

    try:
        import winreg
    except ImportError:  # pragma: no cover - Windows-only interpreter feature
        return None

    path = r"SOFTWARE\Microsoft\Cryptography"
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, path) as key:
            value, _ = winreg.QueryValueEx(key, "MachineGuid")
    except OSError:
        LOGGER.debug("Could not read the Windows MachineGuid")
        return None

    text = str(value).strip()
    return text.encode("utf-8") if text else None


def _linux_machine_id() -> bytes | None:
    if platform.system() != "Linux":
        return None

    for path in (Path("/etc/machine-id"), Path("/var/lib/dbus/machine-id")):
        try:
            text = path.read_text(encoding="utf-8").strip()
        except OSError:
            continue
        if text:
            return text.encode("utf-8")
    return None


def _hostname_and_mac() -> bytes | None:
    hostname = platform.node().strip()
    node = uuid.getnode()
    if not hostname and not node:
        return None
    return f"{hostname}|{node}".encode("utf-8")
