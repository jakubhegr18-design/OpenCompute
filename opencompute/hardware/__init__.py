"""Hardware detection, independent of the Coordinator.

This package only reads local hardware information. It performs no network
requests, does not register workers and starts no background loops, so the
future Worker Agent can reuse it on any computer.
"""

from .detector import detect_hardware
from .models import CpuInfo, GpuInfo, HardwareInfo, MemoryInfo

__all__ = [
    "CpuInfo",
    "GpuInfo",
    "HardwareInfo",
    "MemoryInfo",
    "detect_hardware",
]
