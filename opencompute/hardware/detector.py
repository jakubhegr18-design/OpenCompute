"""Top-level hardware detection.

Each component is isolated: a failure in CPU, memory or GPU detection is logged
and replaced with an empty/partial result rather than crashing the caller.
"""

from __future__ import annotations

import logging

from .cpu import detect_cpu
from .gpu import detect_nvidia_gpus
from .memory import detect_memory
from .models import CpuInfo, HardwareInfo, MemoryInfo

LOGGER = logging.getLogger(__name__)


def detect_hardware() -> HardwareInfo:
    """Detect CPU, physical RAM and NVIDIA GPUs on this computer.

    This function is read-only, performs no network requests and never raises
    for ordinary detection failures.
    """
    try:
        cpu = detect_cpu()
    except Exception:
        LOGGER.exception("CPU detection failed; continuing with unknown CPU")
        cpu = CpuInfo()

    try:
        memory = detect_memory()
    except Exception:
        LOGGER.exception("Memory detection failed; continuing with unknown RAM")
        memory = MemoryInfo()

    try:
        gpus = detect_nvidia_gpus()
    except Exception:
        LOGGER.exception("GPU detection failed; continuing without GPUs")
        gpus = []

    return HardwareInfo(cpu=cpu, memory=memory, gpus=gpus)
