"""NVIDIA GPU detection via NVML (optional) or ``nvidia-smi`` (fallback)."""

from __future__ import annotations

import csv
import importlib
import io
import logging
import math
import subprocess
from typing import Any

from ..models import GpuInfo
from ..units import bytes_to_mb

LOGGER = logging.getLogger(__name__)

NVIDIA_SMI_TIMEOUT_SECONDS = 5.0
NVIDIA_SMI_COMMAND = (
    "nvidia-smi",
    "--query-gpu=index,name,memory.total,memory.free,memory.used,"
    "utilization.gpu,utilization.memory",
    "--format=csv,noheader,nounits",
)


def detect_nvidia_gpus() -> list[GpuInfo]:
    """Return every detected NVIDIA GPU.

    NVML is used when its Python binding (``pynvml``) is importable. If NVML is
    missing or fails, ``nvidia-smi`` is tried once. No GPU, missing tools,
    timeouts and malformed output all produce an empty or partial list instead
    of an exception.
    """
    nvml = _load_nvml()
    if nvml is not None:
        try:
            return _detect_with_nvml(nvml)
        except Exception:
            LOGGER.warning(
                "NVML detection failed; falling back to nvidia-smi",
                exc_info=True,
            )

    result = _run_nvidia_smi()
    if result is None or result.returncode != 0:
        if result is not None:
            LOGGER.info(
                "nvidia-smi exited with code %s; no NVIDIA GPU information",
                result.returncode,
            )
        return []

    return _parse_nvidia_smi_output(result.stdout or "")


def _load_nvml() -> Any | None:
    """Import the optional NVML binding without making it a dependency."""
    try:
        return importlib.import_module("pynvml")
    except ImportError:
        return None
    except Exception:
        LOGGER.warning("Could not import the NVML binding", exc_info=True)
        return None


def _detect_with_nvml(nvml: Any) -> list[GpuInfo]:
    nvml.nvmlInit()
    try:
        count = int(nvml.nvmlDeviceGetCount())
        gpus: list[GpuInfo] = []

        for index in range(max(count, 0)):
            try:
                handle = nvml.nvmlDeviceGetHandleByIndex(index)
            except Exception:
                LOGGER.warning("NVML could not access GPU %d", index, exc_info=True)
                continue

            name = _clean_name(_nvml_value(nvml, "nvmlDeviceGetName", handle))
            total_mb = free_mb = used_mb = None
            utilization = memory_utilization = None

            try:
                memory = nvml.nvmlDeviceGetMemoryInfo(handle)
                total_mb = _bytes_mb(getattr(memory, "total", None))
                free_mb = _bytes_mb(getattr(memory, "free", None))
                used_mb = _bytes_mb(getattr(memory, "used", None))
            except Exception:
                LOGGER.debug(
                    "NVML memory information unavailable for GPU %d",
                    index,
                    exc_info=True,
                )

            try:
                rates = nvml.nvmlDeviceGetUtilizationRates(handle)
                utilization = _percent(getattr(rates, "gpu", None))
                memory_utilization = _percent(getattr(rates, "memory", None))
            except Exception:
                LOGGER.debug(
                    "NVML utilization unavailable for GPU %d",
                    index,
                    exc_info=True,
                )

            gpus.append(
                GpuInfo(
                    index=index,
                    name=name,
                    total_vram_mb=total_mb,
                    free_vram_mb=free_mb,
                    used_vram_mb=used_mb,
                    utilization_percent=utilization,
                    memory_utilization_percent=memory_utilization,
                    source="nvml",
                )
            )

        return gpus
    finally:
        try:
            nvml.nvmlShutdown()
        except Exception:
            LOGGER.debug("NVML shutdown failed", exc_info=True)


def _nvml_value(nvml: Any, function_name: str, handle: Any) -> object:
    try:
        return getattr(nvml, function_name)(handle)
    except Exception:
        LOGGER.debug("%s failed", function_name, exc_info=True)
        return None


def _run_nvidia_smi() -> subprocess.CompletedProcess[str] | None:
    """Run one fixed, read-only nvidia-smi query with a timeout."""
    try:
        return subprocess.run(
            list(NVIDIA_SMI_COMMAND),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=NVIDIA_SMI_TIMEOUT_SECONDS,
            check=False,
        )
    except FileNotFoundError:
        LOGGER.info("nvidia-smi is not installed; no NVIDIA GPU information")
        return None
    except subprocess.TimeoutExpired:
        LOGGER.warning(
            "nvidia-smi timed out after %s seconds",
            NVIDIA_SMI_TIMEOUT_SECONDS,
        )
        return None
    except OSError:
        LOGGER.warning("Could not run nvidia-smi", exc_info=True)
        return None


def _parse_nvidia_smi_output(stdout: str) -> list[GpuInfo]:
    if not stdout.strip():
        return []

    gpus: list[GpuInfo] = []
    reader = csv.reader(io.StringIO(stdout), skipinitialspace=True)

    for line_number, row in enumerate(reader, start=1):
        if not row or all(not cell.strip() for cell in row):
            continue
        if len(row) != 7:
            LOGGER.warning(
                "Ignoring malformed nvidia-smi row %d (expected 7 fields)",
                line_number,
            )
            continue

        index = _int_or_none(row[0])
        if index is None or index < 0:
            LOGGER.warning(
                "Ignoring nvidia-smi row %d with an invalid GPU index",
                line_number,
            )
            continue

        gpus.append(
            GpuInfo(
                index=index,
                name=_clean_name(row[1]),
                total_vram_mb=_int_or_none(row[2]),
                free_vram_mb=_int_or_none(row[3]),
                used_vram_mb=_int_or_none(row[4]),
                utilization_percent=_percent(row[5]),
                memory_utilization_percent=_percent(row[6]),
                source="nvidia-smi",
            )
        )

    return sorted(gpus, key=lambda gpu: gpu.index)


def _bytes_mb(value: object) -> int | None:
    if value is None:
        return None
    try:
        number = int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    return bytes_to_mb(number) if number >= 0 else None


def _int_or_none(value: object) -> int | None:
    if not isinstance(value, str):
        return None
    try:
        number = int(value.strip())
    except ValueError:
        return None
    return number if number >= 0 else None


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


def _clean_name(value: object) -> str | None:
    if isinstance(value, bytes):
        value = value.decode("utf-8", errors="replace")
    if not isinstance(value, str):
        return None
    cleaned = value.strip()
    if not cleaned or cleaned.upper() == "N/A":
        return None
    return cleaned[:200]
