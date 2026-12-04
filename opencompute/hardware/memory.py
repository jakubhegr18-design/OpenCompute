"""Physical RAM detection using psutil."""

from __future__ import annotations

import logging

import psutil

from .models import MemoryInfo
from .units import bytes_to_mb

LOGGER = logging.getLogger(__name__)


def detect_memory() -> MemoryInfo:
    """Read physical RAM totals from ``psutil.virtual_memory()``."""
    try:
        virtual_memory = psutil.virtual_memory()
    except Exception:
        LOGGER.exception("Memory detection failed")
        return MemoryInfo()

    total_mb = _mb(getattr(virtual_memory, "total", None))
    available_mb = _mb(getattr(virtual_memory, "available", None))
    used_mb = _mb(getattr(virtual_memory, "used", None))
    utilization = _percent(getattr(virtual_memory, "percent", None))

    return MemoryInfo(
        total_mb=total_mb,
        available_mb=available_mb,
        used_mb=used_mb,
        utilization_percent=utilization,
    )


def _mb(value: object) -> int | None:
    if value is None:
        return None
    try:
        number = int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    return bytes_to_mb(number) if number >= 0 else None


def _percent(value: object) -> float | None:
    if value is None:
        return None
    try:
        number = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    if not 0 <= number <= 100:
        return None
    return round(number, 1)
