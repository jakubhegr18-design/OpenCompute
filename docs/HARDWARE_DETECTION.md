# Hardware Detection (Phase 3.1)

The `opencompute.hardware` package reads the local computer's CPU, physical RAM
and NVIDIA GPU information. It is independent of the Coordinator: it makes no
network requests, registers no workers, starts no background loops and needs no
administrator rights.

It exists so the Worker Agent (Phase 3.2) can describe a computer accurately
before registering it.

## How to run it

```powershell
cd C:\Users\petrh\Documents\OpenCompute
.\.venv\Scripts\Activate.ps1
python -m opencompute.hardware
```

From Python:

```python
from opencompute.hardware import detect_hardware

hardware = detect_hardware()
print(hardware.cpu)
print(hardware.memory)
for gpu in hardware.gpus:
    print(gpu)
```

The command prints JSON and exits. It is meant for inspection and for future
use by the Worker Agent, not as a long-running service.

## Example output

The following is real output from PC1 on 2026-12-04. Values change between
runs because they are a live snapshot:

```json
{
  "cpu": {
    "model": "AMD Ryzen 5 5600 6-Core Processor",
    "physical_cores": 6,
    "logical_cores": 12
  },
  "memory": {
    "total_mb": 16273,
    "available_mb": 2467,
    "used_mb": 13805,
    "utilization_percent": 84.8
  },
  "gpus": [
    {
      "index": 0,
      "name": "NVIDIA GeForce RTX 4060",
      "vendor": "nvidia",
      "total_vram_mb": 8188,
      "free_vram_mb": 6752,
      "used_vram_mb": 1206,
      "utilization_percent": 7.0,
      "memory_utilization_percent": 4.0,
      "source": "nvidia-smi"
    }
  ]
}
```

A computer without an NVIDIA GPU produces an empty `gpus` list. Any field that
could not be read is `null`; the detector never fills in a guessed value.

## What is detected

### CPU (`CpuInfo`)

| Field | Source |
|---|---|
| `model` | Windows: registry `ProcessorNameString`. Linux: `/proc/cpuinfo` `model name`. Fallback: `platform.processor()` / `platform.machine()` |
| `physical_cores` | `psutil.cpu_count(logical=False)` |
| `logical_cores` | `psutil.cpu_count(logical=True)` |

### Memory (`MemoryInfo`)

| Field | Source |
|---|---|
| `total_mb` | `psutil.virtual_memory().total` |
| `available_mb` | `psutil.virtual_memory().available` |
| `used_mb` | `psutil.virtual_memory().used` |
| `utilization_percent` | `psutil.virtual_memory().percent` |

This is **physical RAM**, not swap or virtual memory.

### GPU (`GpuInfo`, list)

NVIDIA only in this phase. Multiple GPUs are returned as multiple list entries.

| Field | Meaning |
|---|---|
| `index` | Zero-based GPU index |
| `name` | GPU model name |
| `vendor` | `nvidia` today; the field exists for future AMD/Intel backends |
| `total_vram_mb` | Total VRAM |
| `free_vram_mb` | Free VRAM at detection time |
| `used_vram_mb` | Used VRAM at detection time |
| `utilization_percent` | GPU compute utilization |
| `memory_utilization_percent` | GPU memory-controller utilization |
| `source` | `nvml` or `nvidia-smi` — records how the values were obtained |

## GPU detection order

1. **NVML**, if the optional `pynvml` Python binding is already importable.
2. **`nvidia-smi`**, as a fallback.

`pynvml` is deliberately not a dependency. If it is not installed, the detector
uses `nvidia-smi`; on PC1 that is the path in use. Do not install CUDA or
machine-learning frameworks just for detection.

The `nvidia-smi` call is a single fixed, read-only command:

```text
nvidia-smi --query-gpu=index,name,memory.total,memory.free,memory.used,utilization.gpu,utilization.memory --format=csv,noheader,nounits
```

It runs without a shell, with a **5-second timeout**, and is called once per
detection. No user input is ever passed to it.

Failure handling:

| Situation | Result |
|---|---|
| No NVIDIA GPU | Empty `gpus` list |
| `pynvml` missing | Fall back to `nvidia-smi` |
| NVML reports zero GPUs | Empty list; `nvidia-smi` is not run |
| NVML raises an error | Fall back to `nvidia-smi` once |
| `nvidia-smi` missing | Empty list, logged |
| `nvidia-smi` times out | Empty list, logged |
| Non-zero exit status | Empty list, logged |
| Malformed/partial row | That row is skipped; other rows are kept |
| Missing measurement (`[N/A]`) | `null` for that field |

## Units

All memory values are whole MB. `psutil` reports bytes and is converted with
`1 MB = 1024 × 1024 bytes`. NVIDIA reports binary units (MiB); the project
labels them MB for consistency. VRAM figures such as `8188` therefore mean
MiB as reported by the driver, not decimal megabytes.

## Reliability and isolation

- Each component (CPU, memory, GPU) is wrapped separately in `detector.py`. If
  one fails, the others are still returned and the failure is logged.
- Detection is read-only and creates no background tasks.
- GPU output parsing tolerates extra whitespace, `[N/A]`, invalid percentages
  and missing rows.
- Values outside valid ranges (negative memory, utilization above 100%) become
  `null` rather than being clamped or invented.

## Models

The models live in `opencompute/hardware/models.py` and are intentionally
separate from the Coordinator's registration models. Hardware models describe
what the detector **observed**; Coordinator models describe what a worker
**claims** when it registers. They are Pydantic v2 models with
`extra="forbid"` and `frozen=True`.

## Limitations

- **Snapshot only.** There is no polling or monitoring loop; CPU/RAM/GPU
  utilization is read once per call. Live monitoring is Phase 3.3.
- **NVIDIA only.** AMD and Intel GPUs are not detected yet.
- **NVML is optional and not installed by default**, so most Windows machines
  use `nvidia-smi`.
- **Utilization is instantaneous** and can fluctuate significantly between
  runs.
- **No temperature, power, or per-process GPU memory** yet.
- **Physical vs. logical cores** depend on what the platform reports; some
  virtual machines report unusual values.
- **No network or registration.** This module never contacts the Coordinator.

## Tests

Hardware tests mock `psutil`, NVML and `nvidia-smi`, so they do not require an
NVIDIA GPU:

```powershell
.\.venv\Scripts\python.exe -m pytest -q
ruff check .
```
