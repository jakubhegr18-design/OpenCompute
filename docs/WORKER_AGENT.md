# Worker Agent (Phase 3.3)

The Worker Agent turns one computer into an OpenCompute worker. It detects the
local hardware, registers with the Coordinator, keeps the registration alive
with heartbeats and reports live CPU, RAM and GPU utilization.

It is deliberately limited in this phase:

- It **does** detect hardware, register, heartbeat and sample live resources.
- It **does not** execute tasks or run inference. Resource limits are advisory
  until task routing exists.

The agent lives in `opencompute/agent/` and is separate from the Coordinator,
which lives in `opencompute/coordinator/`.

## Prerequisites

1. Python and the project environment are set up (see the README).
2. The Coordinator is running and reachable, by default at
   `http://127.0.0.1:8000`.
3. The Coordinator heartbeat timeout is longer than the agent's heartbeat
   interval. With the defaults, the Coordinator timeout is 15 seconds and the
   agent sends a heartbeat every 5 seconds.

No administrator rights are needed.

## Run the agent

Start the Coordinator in one PowerShell window:

```powershell
cd C:\Users\petrh\Documents\OpenCompute
.\.venv\Scripts\Activate.ps1
uvicorn opencompute.coordinator.main:app --reload
```

Start the agent in a second window:

```powershell
cd C:\Users\petrh\Documents\OpenCompute
.\.venv\Scripts\Activate.ps1
python -m opencompute.agent --worker-id pc1 --display-name "PC1" --heartbeat-interval 5
```

The agent logs registration, heartbeat failures and recovery attempts, then
keeps running until you press **Ctrl+C**. Accepted heartbeats are logged only at
`DEBUG` level to keep the output readable.

To register once and exit (useful as a smoke test):

```powershell
python -m opencompute.agent --worker-id pc1-once --once
```

The worker will go offline after the Coordinator timeout because no heartbeats
follow, which is expected for `--once`.

## Run a local simulation (Phase 4)

Start the Coordinator first, then run this in another terminal:

```powershell
python -m opencompute.simulation --workers 3
```

The launcher starts multiple Worker Agents concurrently, assigns each a unique
ID (`pc1-sim-01`, `pc1-sim-02`, and so on), and always marks them as simulated.
They use the same registration and heartbeat API as regular agents. Press
**Ctrl+C** to stop every worker started by this launcher. A failed worker stops
its peers and makes the launcher exit with an error.

Options:

| Option | Default | Meaning |
|---|---:|---|
| `--workers COUNT` | `3` | Number of workers, from 1 to 32 |
| `--worker-id-prefix PREFIX` | `pc1-sim` | Prefix used to build unique worker IDs |
| `--display-name-prefix PREFIX` | `PC1 simulated worker` | Display name prefix |
| `--coordinator-url URL` | Agent environment setting or localhost | Coordinator base URL |
| `--heartbeat-interval SECONDS` | `5` | Time between heartbeats |
| `--monitor` | off | Sample host usage for each simulated worker |

The launcher validates all worker IDs and settings before starting any worker.
Monitoring stays off by default to avoid sampling the same physical resources
many times. Simulated workers do not receive virtual hardware or isolated
compute capacity: each one reports the host's detected hardware. The `simulated`
flag is descriptive and is not an authorization or trust boundary.

### Command-line options

| Option | Meaning |
|---|---|
| `--coordinator-url URL` | Coordinator base URL |
| `--worker-id ID` | Unique worker ID (default: generated per machine) |
| `--display-name NAME` | Human-readable name |
| `--simulated` / `--no-simulated` | Mark the worker as simulated or real |
| `--heartbeat-interval SECONDS` | Seconds between heartbeats |
| `--monitor` / `--no-monitor` | Enable or disable live CPU/RAM/GPU sampling |
| `--max-cpu-percent PERCENT` | CPU limit for `accepting_tasks` (default: 90) |
| `--max-memory-percent PERCENT` | RAM limit (default: 90) |
| `--max-gpu-percent PERCENT` | GPU utilization limit (default: 90) |
| `--max-vram-percent PERCENT` | VRAM utilization limit (default: 90) |
| `--log-level LEVEL` | `DEBUG`, `INFO`, `WARNING` or `ERROR` |
| `--once` | Register once and exit |

## Configuration with environment variables

Every setting can be supplied with an environment variable prefixed with
`OPENCOMPUTE_AGENT_`:

| Environment variable | Default | Meaning |
|---|---|---|
| `OPENCOMPUTE_AGENT_COORDINATOR_URL` | `http://127.0.0.1:8000` | Coordinator base URL |
| `OPENCOMPUTE_AGENT_WORKER_ID` | generated `worker-<hash>` | Stable machine-specific worker ID |
| `OPENCOMPUTE_AGENT_DISPLAY_NAME` | `OpenCompute worker` | Display name |
| `OPENCOMPUTE_AGENT_SIMULATED` | `false` | `true` for simulated workers |
| `OPENCOMPUTE_AGENT_TAGS` | `[]` | JSON array, e.g. `'["gpu","local"]'` |
| `OPENCOMPUTE_AGENT_HEARTBEAT_INTERVAL_SECONDS` | `5` | Heartbeat interval |
| `OPENCOMPUTE_AGENT_RETRY_INTERVAL_SECONDS` | `5` | Registration retry delay |
| `OPENCOMPUTE_AGENT_REQUEST_TIMEOUT_SECONDS` | `5` | HTTP request timeout |
| `OPENCOMPUTE_AGENT_MONITOR_ENABLED` | `true` | Sample live CPU/RAM/GPU usage |
| `OPENCOMPUTE_AGENT_MAX_CPU_PERCENT` | `90` | CPU limit for `accepting_tasks` |
| `OPENCOMPUTE_AGENT_MAX_MEMORY_PERCENT` | `90` | RAM limit |
| `OPENCOMPUTE_AGENT_MAX_GPU_PERCENT` | `90` | GPU utilization limit |
| `OPENCOMPUTE_AGENT_MAX_VRAM_PERCENT` | `90` | VRAM utilization limit |

Command-line options override environment variables.

Example:

```powershell
$env:OPENCOMPUTE_AGENT_WORKER_ID = "pc1"
$env:OPENCOMPUTE_AGENT_DISPLAY_NAME = "PC1"
$env:OPENCOMPUTE_AGENT_SIMULATED = "false"
$env:OPENCOMPUTE_AGENT_HEARTBEAT_INTERVAL_SECONDS = "5"
python -m opencompute.agent
```

If the Coordinator uses a shorter timeout for testing, shorten the heartbeat
interval too:

```powershell
# Coordinator window
$env:OPENCOMPUTE_HEARTBEAT_TIMEOUT_SECONDS = "5"
$env:OPENCOMPUTE_MONITOR_INTERVAL_SECONDS = "1"
uvicorn opencompute.coordinator.main:app --reload

# Agent window
python -m opencompute.agent --heartbeat-interval 2
```

## Worker identity

If neither `--worker-id` nor `OPENCOMPUTE_AGENT_WORKER_ID` is set, the agent
generates an ID such as `worker-4f2c9a1b7e30`. It is the first 12 hex characters
of a SHA-256 hash over a stable local machine identifier, so:

- The same computer keeps the same ID across restarts.
- Two computers normally get different IDs without any configuration.
- The raw machine identifier is never sent to the Coordinator.

The machine identifier comes from the Windows `MachineGuid` registry value, the
Linux `/etc/machine-id` file, or hostname plus the node value as a fallback. If
none can be read, the agent falls back to a random ID and warns that it will not
be stable; pass `--worker-id` in that case.

Because the default is machine-specific, do not copy it between computers. Pass
`--worker-id` when you want a human-friendly name such as `pc1`.

## What the agent sends

The agent calls `detect_hardware()` from `opencompute.hardware` **once** at
startup, then maps the result to the Coordinator registration contract:

| Coordinator field | Source |
|---|---|
| `cpu_model` | `hardware.cpu.model` |
| `physical_cores` | `hardware.cpu.physical_cores` |
| `logical_cores` | `hardware.cpu.logical_cores` |
| `total_ram_mb` | `hardware.memory.total_mb` |
| `gpu_model` | First detected GPU's name, if any |
| `vram_mb` | First detected GPU's total VRAM, if any |
| `agent_version` | `opencompute.__version__` |

The Coordinator registration model currently describes **one** GPU, so the
agent reports the first detected GPU. Multi-GPU hardware is still detected by
the hardware package; a future contract can carry the full list.

If a required value (CPU model, core counts or total RAM) is unavailable, the
agent refuses to start rather than inventing a value. The error names the
missing fields.

## Live resource monitoring

After registration, the agent takes one sample per heartbeat and sends it in the
optional heartbeat body:

| Metric field | Meaning |
|---|---|
| `cpu_percent` | CPU utilization since the previous sample |
| `memory_percent` | Physical RAM utilization at sample time |
| `memory_used_mb` | Physical RAM in use, in MB |
| `gpu_utilization_percent` | First NVIDIA GPU compute utilization |
| `vram_percent` | First GPU VRAM utilization |
| `vram_used_mb` | First GPU VRAM in use, in MB |
| `sampled_at` | UTC timestamp of the sample |

Every value is optional. `null` means "not measured", not zero. A machine
without an NVIDIA GPU therefore reports no GPU values instead of failing.

The agent also declares these self-imposed limits at registration:

| Limit | Default | Compared with |
|---|---:|---|
| `max_cpu_percent` | 90 | `cpu_percent` |
| `max_memory_percent` | 90 | `memory_percent` |
| `max_gpu_percent` | 90 | `gpu_utilization_percent` |
| `max_vram_percent` | 90 | `vram_percent` |

The Coordinator compares each new sample with the limits and sets
`accepting_tasks` to `false` when a measured value exceeds its limit. A missing
measurement is ignored, so a CPU-only machine is not excluded by GPU limits. The
flag is advisory: no task scheduler consumes it yet.

The constructor primes `psutil.cpu_percent(interval=None)` so the first
heartbeat covers the time between startup and registration instead of reporting
an artificial zero.

Sampling is fault-isolated. If CPU, memory or GPU data cannot be read, only that
measurement becomes `null`. If the sampler raises unexpectedly, the heartbeat is
still sent without metrics; the agent does not stop. Use `--no-monitor` to skip
sampling entirely.

## Failure behavior

| Event | Agent behavior |
|---|---|
| Coordinator unreachable during registration | Logs a warning and retries every `retry_interval_seconds` |
| Coordinator returns 5xx during registration | Retries |
| Coordinator returns 409 Conflict | Logs a clear error and exits with status 1. No heartbeat is sent |
| Coordinator returns another 4xx during registration | Logs the rejection and exits with status 1 |
| Heartbeat returns 404 | The Coordinator lost its in-memory state; the agent re-registers immediately |
| Heartbeat returns another 4xx | Logs the rejection and exits with status 1 |
| Heartbeat fails with a network error or 5xx | Logs a warning and retries on the next interval |
| A CPU, RAM or GPU measurement fails | Stores `null` for that value; other measurements and the heartbeat continue |
| The sampler raises unexpectedly | Sends the heartbeat without metrics and logs a warning |
| Ctrl+C (`SIGINT`) | Stops cleanly between heartbeats |
| `SIGTERM` on POSIX | Stops cleanly between heartbeats |

A 409 is never treated as success. Heartbeating an ID that belongs to another
worker would make that machine appear alive under an identity this agent does
not own, so the agent stops instead. The Coordinator store is in memory, so a
Coordinator restart clears registrations and the next registration normally
succeeds. If a 409 still occurs, stop the other agent using that ID or choose a
different `--worker-id`.

The Coordinator does not currently support updating hardware for an existing
worker ID; use a new ID or restart the Coordinator if the hardware description
changed.

## Example output

```text
2026-12-04 20:44:20,590 INFO opencompute.agent.runner: Registering worker 'pc1' with the Coordinator at http://127.0.0.1:8000
2026-12-04 20:44:20,603 INFO opencompute.agent.runner: Registered worker 'pc1' (status=online)
2026-12-04 20:44:20,604 INFO opencompute.agent.runner: Sending heartbeats every 5.0s
```

`DEBUG` additionally logs every accepted heartbeat, including
`accepting_tasks`. Add `--no-monitor` if you only want connectivity testing
without sampling hardware.

## Verify from PowerShell

While the agent is running, in a third window:

```powershell
Invoke-RestMethod -Uri "http://127.0.0.1:8000/api/v1/workers/pc1" |
    Select-Object worker_id, simulated, status, accepting_tasks, metrics

Invoke-RestMethod -Uri "http://127.0.0.1:8000/api/v1/workers?status=online" |
    Format-Table worker_id, simulated, status, accepting_tasks
```

`metrics` shows the most recent sample, for example `cpu_percent`,
`memory_percent`, `gpu_utilization_percent`, `vram_percent` and `sampled_at`.
To watch `accepting_tasks` flip, start the agent with a low threshold such as
`--max-cpu-percent 5` and put some load on the CPU.

Stop the agent and wait longer than the Coordinator timeout; the same worker
should become `offline`. Restart the agent and it should return to `online`.

## Limitations

- **Resource limits are advisory.** The Coordinator reports `accepting_tasks`
  but nothing schedules or throttles work yet.
- **One GPU in the registration and metrics contract.** Only the first detected
  GPU is described and sampled.
- **No hardware updates for an existing worker ID.** The Coordinator has no
  update endpoint yet; limits and hardware are fixed at registration.
- **Sampling is best-effort.** A failed measurement becomes `null`, and the
  previous sample stays visible until a newer heartbeat arrives.
- **In-memory Coordinator.** Restarting the Coordinator forgets workers; the
  agent recovers by re-registering after a heartbeat 404.
- **No authentication or TLS.** Keep both processes on localhost or a trusted
  network until Phase 6.
- **No daemon/service integration.** The agent is a foreground process.
- **Heartbeat timing is not adaptive.** The interval is fixed; it must be
  shorter than the Coordinator timeout or the worker will flap.
- **Ctrl+C is the clean shutdown path.** On Windows, `TerminateProcess` (for
  example `Stop-Process`) does not run the graceful shutdown handler.

## Tests

Agent tests use a fake HTTP transport and a scriptable client; no Coordinator
or network is required:

```powershell
.\.venv\Scripts\python.exe -m pytest -q
ruff check .
```
