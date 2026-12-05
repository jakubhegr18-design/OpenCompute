"""Live resource sampling for the Worker Agent.

The sampler reads changing CPU, RAM and first-GPU utilization values. It does
not detect static hardware; that remains the job of ``opencompute.hardware``.

Every component is isolated. A failure in one source produces ``None`` for that
measurement instead of stopping the heartbeat loop.
"""

from __future__ import annotations

import logging
import math
from collections.abc import Callable
from datetime import datetime, timezone

import psutil

from ..coordinator.models import WorkerMetrics
from ..hardware.gpu import detect_nvidia_gpus
from ..hardware.models import GpuInfo
from ..hardware.units import bytes_to_mb

LOGGER = logging.getLogger(__name__)


class ResourceSampler:
    """Take live resource samples from this computer.

    ``psutil.cpu_percent(interval=None)`` reports usage since the previous
    call. The constructor primes the counter so the first real sample covers
    the time between agent startup and the first heartbeat rather than
    returning an artificial zero.
    """

    def __init__(
        self,
        *,
        gpu_sampler: Callable[[], list[GpuInfo]] = detect_nvidia_gpus,
    ) -> None:
        self._gpu_sampler = gpu_sampler
        self._prime_cpu_counter()

    def sample(self) -> WorkerMetrics:
        """Return one live sample, with unavailable values set to ``None``."""
        cpu_percent = self._cpu_percent()
        memory_percent, memory_used_mb = self._memory()

        try:
            gpus = self._gpu_sampler()
        except Exception:
            LOGGER.warning("GPU sampling failed; continuing without GPU data")
            gpus = []
        gpu = gpus[0] if gpus else None

        return WorkerMetrics(
            cpu_percent=cpu_percent,
            memory_percent=memory_percent,
            memory_used_mb=memory_used_mb,
            gpu_utilization_percent=(
                _percent(gpu.utilization_percent) if gpu else None
            ),
            vram_percent=_vram_percent(gpu),
            vram_used_mb=gpu.used_vram_mb if gpu else None,
            sampled_at=datetime.now(timezone.utc),
        )

    def _prime_cpu_counter(self) -> None:
        try:
            psutil.cpu_percent(interval=None)
        except Exception:
            LOGGER.debug("Could not prime the CPU utilization counter", exc_info=True)

    def _cpu_percent(self) -> float | None:
        try:
            return _percent(psutil.cpu_percent(interval=None))
        except Exception:
            LOGGER.warning("CPU sampling failed", exc_info=True)
            return None

    def _memory(self) -> tuple[float | None, int | None]:
        try:
            memory = psutil.virtual_memory()
        except Exception:
            LOGGER.warning("Memory sampling failed", exc_info=True)
            return None, None

        return (
            _percent(getattr(memory, "percent", None)),
            _mb(getattr(memory, "used", None)),
        )


def _vram_percent(gpu: GpuInfo | None) -> float | None:
    if gpu is None or not gpu.total_vram_mb or gpu.used_vram_mb is None:
        return None
    return _percent(gpu.used_vram_mb / gpu.total_vram_mb * 100)


def _percent(value: object) -> float | None:
    if value is None:
        return None
    try:
        number = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number) or not 0 <= number <= 100:
        return None
    return round(number, 1)


def _mb(value: object) -> int | None:
    if value is None:
        return None
    try:
        number = int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    return bytes_to_mb(number) if number >= 0 else None
