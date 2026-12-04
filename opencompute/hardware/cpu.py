"""CPU detection using psutil and platform facilities."""

from __future__ import annotations

import logging
import platform
from collections.abc import Callable

import psutil

from .models import CpuInfo

LOGGER = logging.getLogger(__name__)


def detect_cpu() -> CpuInfo:
    """Detect CPU model and core counts.

    Every field is optional. If one source fails, the others are still used.
    """
    model = _safe(_cpu_model_name)
    physical_cores = _positive_int(_safe(lambda: psutil.cpu_count(logical=False)))
    logical_cores = _positive_int(_safe(lambda: psutil.cpu_count(logical=True)))

    return CpuInfo(
        model=model,
        physical_cores=physical_cores,
        logical_cores=logical_cores,
    )


def _safe(read: Callable[[], object]) -> object:
    """Call a reader, returning None instead of propagating a failure."""
    try:
        return read()
    except Exception:
        LOGGER.warning("CPU information source failed", exc_info=True)
        return None


def _cpu_model_name() -> str | None:
    """Read a human-readable CPU name where the platform allows it."""
    system = platform.system()

    if system == "Windows":
        name = _windows_cpu_name()
        if name:
            return name
    elif system == "Linux":
        name = _linux_cpu_name()
        if name:
            return name

    # Fallback: less friendly, but still real information from the platform.
    for candidate in (platform.processor(), platform.machine()):
        cleaned = _clean(candidate)
        if cleaned:
            return cleaned
    return None


def _windows_cpu_name() -> str | None:
    try:
        import winreg
    except ImportError:  # pragma: no cover - Windows-only interpreter feature
        return None

    path = r"HARDWARE\DESCRIPTION\System\CentralProcessor\0"
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, path) as key:
            value, _ = winreg.QueryValueEx(key, "ProcessorNameString")
    except OSError:
        LOGGER.debug("Could not read the CPU name from the Windows registry")
        return None

    return _clean(value)


def _linux_cpu_name() -> str | None:
    try:
        with open("/proc/cpuinfo", encoding="utf-8", errors="replace") as cpuinfo:
            for line in cpuinfo:
                key, separator, value = line.partition(":")
                if separator and key.strip().lower() == "model name":
                    return _clean(value)
    except OSError:
        LOGGER.debug("Could not read /proc/cpuinfo")
    return None


def _clean(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    cleaned = value.strip()
    return cleaned or None


def _positive_int(value: object) -> int | None:
    if value is None:
        return None
    try:
        number = int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    return number if number > 0 else None
