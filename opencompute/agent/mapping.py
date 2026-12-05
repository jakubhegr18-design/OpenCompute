"""Convert detected hardware into a Coordinator registration payload.

The hardware module reports what it *observed*; the Coordinator registration
model describes what a worker *claims*. This module is the single place where
the two are mapped, so the Worker Agent never builds payloads by hand.
"""

from __future__ import annotations

from pydantic import ValidationError

from .. import __version__
from ..coordinator.models import HardwareInfo as RegistrationHardwareInfo
from ..coordinator.models import WorkerLimits, WorkerRegistration
from ..hardware.models import HardwareInfo
from .config import AgentSettings


class HardwareRegistrationError(Exception):
    """Base error for hardware that cannot be turned into a registration."""


class MissingHardwareError(HardwareRegistrationError):
    """Raised when required hardware facts could not be detected."""

    def __init__(self, fields: list[str]) -> None:
        self.fields = fields
        listed = ", ".join(fields)
        super().__init__(
            f"Required hardware information is unavailable: {listed}. "
            "The agent will not invent values."
        )


class InvalidHardwareError(HardwareRegistrationError):
    """Raised when detected hardware fails Coordinator validation."""


def build_registration(
    hardware: HardwareInfo,
    settings: AgentSettings,
) -> WorkerRegistration:
    """Build the registration payload from a hardware snapshot.

    The Coordinator registration model currently describes a single GPU, so
    the first detected GPU is reported. All detected GPUs remain available in
    the hardware package for a future multi-GPU contract.

    Raises:
        MissingHardwareError: if a field required by the Coordinator is absent.
        InvalidHardwareError: if the values are internally inconsistent.
    """
    required = {
        "cpu.model": hardware.cpu.model,
        "cpu.physical_cores": hardware.cpu.physical_cores,
        "cpu.logical_cores": hardware.cpu.logical_cores,
        "memory.total_mb": hardware.memory.total_mb,
    }
    missing = [name for name, value in required.items() if value is None]
    if missing:
        raise MissingHardwareError(missing)

    gpu_model = None
    vram_mb = None
    if hardware.gpus and hardware.gpus[0].name:
        primary_gpu = hardware.gpus[0]
        gpu_model = primary_gpu.name
        vram_mb = primary_gpu.total_vram_mb

    try:
        return WorkerRegistration(
            worker_id=settings.worker_id,
            display_name=settings.display_name,
            simulated=settings.simulated,
            hardware=RegistrationHardwareInfo(
                cpu_model=hardware.cpu.model,
                physical_cores=hardware.cpu.physical_cores,
                logical_cores=hardware.cpu.logical_cores,
                total_ram_mb=hardware.memory.total_mb,
                gpu_model=gpu_model,
                vram_mb=vram_mb,
            ),
            tags=settings.tags,
            limits=WorkerLimits(
                max_cpu_percent=settings.max_cpu_percent,
                max_memory_percent=settings.max_memory_percent,
                max_gpu_percent=settings.max_gpu_percent,
                max_vram_percent=settings.max_vram_percent,
            ),
            agent_version=__version__,
        )
    except ValidationError as exc:
        raise InvalidHardwareError(
            f"Detected hardware is not a valid registration: {exc}"
        ) from exc
