# OpenCompute

An open-source distributed AI computing platform that connects computers and
coordinates their computing resources for AI workloads.

> **Warning: OpenCompute is not ready for untrusted or public networks.** The
> current prototype has authenticated enrollment and heartbeats plus request
> guards, but does not yet have a reviewed deployment setup, complete
> operational hardening, or task isolation. Keep it on loopback while developing.

> Status: **Phase 6 security foundation in progress** — the Worker Agent detects hardware, enrolls,
> sends heartbeats and now includes live CPU, RAM and GPU utilization samples.
> Workers declare resource limits and the Coordinator reports whether each worker
> is currently accepting tasks.
> The Coordinator, SQLite persistence, hardware detection, Worker Agent and
> advisory worker recommendations are implemented. Authenticated enrollment,
> revocation, TLS verification settings, request guards and rate limits are
> implemented in the current development branch; Phase 6 remains in progress.
> Task assignment, multi-computer deployment guidance and inference are
> **not implemented yet**. No performance or
> environmental benefit is claimed.

## ⚠️ Not ready for untrusted networks

OpenCompute is an early experimental prototype and is **not ready for untrusted
or public networks**. Use it for development, testing and learning on machines
you control.

- **Localhost remains the supported development setup.** The Agent requires
  verified HTTPS for non-loopback URLs, and the Coordinator rejects non-loopback
  plaintext requests. A reviewed deployment guide and further hardening remain.
- **No task execution, isolation or sandboxing**, and resource limits are
  advisory only.
- **Localhost or trusted network only.** Do not expose the Coordinator or Worker
  Agent to the public internet, and do not run untrusted workloads.

Do not rely on OpenCompute to protect your computer, your data or anyone else's.
See [Limitations](#limitations) and [Disclaimer](#disclaimer) for details.

## Goals

- Hardware-aware task routing.
- Worker discovery and resource monitoring.
- Distributed AI inference across multiple computers.
- Integration with existing inference engines.
- An open ecosystem for developers and hardware contributors.
- Better utilization of existing hardware.

## Current milestone

The Coordinator and local simulation can:

- Register a worker (real or simulated) with validated hardware data.
- Reject duplicate worker IDs with `409 Conflict`.
- Accept heartbeats and refresh `last_seen_at`.
- Mark workers offline when heartbeats stop, using a configurable timeout.
- Bring an offline worker back online when a heartbeat arrives.
- List workers, fetch one by ID, and filter by `online`/`offline`.
- Distinguish simulated workers via an explicit `simulated` flag.
- Store the latest resource sample from each heartbeat and flag workers that
  exceed their declared CPU, RAM, GPU or VRAM limits with
  `accepting_tasks: false`.
- Recommend an eligible worker from bounded CPU, RAM, VRAM and tag requirements,
  ranking online workers by fresh reported load.

Worker registrations and credential hashes are stored in SQLite and survive Coordinator restarts.
The local simulator can run several marked simulated Worker Agents at once.
The storage adapter implements the existing `WorkerStore` interface, so the
The Coordinator database is local to the Coordinator. Enrollment and heartbeat
requests require role-specific bearer credentials.

The hardware detector can also run on its own on any computer:

- Read the CPU model and physical/logical core counts.
- Read total, available and used physical RAM plus utilization percentage.
- Detect one or more NVIDIA GPUs and their VRAM and utilization figures.

Hardware detection is read-only, makes no network requests and never registers
a worker by itself.

The Worker Agent builds on that detection. On one computer it can:

- Detect CPU, RAM and NVIDIA GPU information once at startup.
- Register a real or simulated worker with the Coordinator.
- Sample live CPU, RAM and first-GPU utilization on every heartbeat.
- Declare resource limits and let the Coordinator compute `accepting_tasks`.
- Send heartbeats on a configurable interval.
- Continue local hardware sampling during temporary Coordinator outages and
  reconnect automatically when the Coordinator returns.
- Retry when the Coordinator is temporarily unavailable.
- Re-register automatically if the Coordinator restarts and forgets the worker.

The agent is a foreground process in this phase. It does not execute tasks or
run inference yet. Routing recommendations and resource limits are advisory;
the Coordinator does not assign tasks or reserve worker capacity.

## Project structure

```text
SECURITY.md       # vulnerability disclosure policy
opencompute/
  coordinator/
    api.py        # HTTP routes
    clock.py      # Clock protocol + system clock
    config.py     # environment-based settings
    main.py       # FastAPI app factory and lifespan
    models.py     # Pydantic request/response models and validation
    monitor.py    # background offline detector
    registry.py   # registration, heartbeat and ageing logic
    store.py      # WorkerStore protocol + in-memory implementation
    sqlite_store.py      # persistent SQLite implementation
    migrations.py        # versioned SQLite schema migrations
    process_lock.py      # one Coordinator process per database
    database_security.py # database directory and file permissions
  agent/
    __init__.py   # public agent API
    __main__.py   # python -m opencompute.agent
    client.py     # Coordinator HTTP client and typed errors
    config.py     # environment/CLI settings
    machine_id.py # stable hashed worker identity
    mapping.py    # detected hardware -> registration payload
    monitoring.py # live CPU/RAM/GPU sampling
    runner.py     # register + heartbeat lifecycle
  hardware/
    __init__.py   # public hardware detection API
    __main__.py   # python -m opencompute.hardware (JSON output)
    cpu.py        # CPU model and core detection
    detector.py   # fault-isolated top-level detection
    memory.py     # physical RAM detection
    models.py     # CpuInfo, MemoryInfo, GpuInfo, HardwareInfo
    units.py      # byte/MB conversion
    gpu/
      __init__.py # GPU backend registry
      nvidia.py   # NVML (optional) + nvidia-smi fallback
tests/            # pytest unit, API and concurrency tests
docs/
  API.md                      # endpoint reference and PowerShell examples
  HARDWARE_DETECTION.md       # hardware detection methods and output
  SECURITY_ARCHITECTURE.md    # proposed auth, enrollment, persistence and TLS design
  THREAT_MODEL.md             # assets, trust boundaries and attack scenarios
  WORKER_AGENT.md             # agent setup, configuration and behavior
  TECHNOLOGY_EVALUATION.md    # evaluation of PAIR, Ollama, llama.cpp, etc.
```

## Development environment

- Python 3.14 (virtual environment in `.venv`)
- FastAPI + Uvicorn
- pytest

### Setup (Windows PowerShell)

```powershell
cd C:\Users\petrh\Documents\OpenCompute
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

If activation is blocked by Windows:

```powershell
Set-ExecutionPolicy -Scope CurrentUser -ExecutionPolicy RemoteSigned
```

### Run the Coordinator

```powershell
cd C:\Users\petrh\Documents\OpenCompute
.\.venv\Scripts\Activate.ps1
python -m opencompute.coordinator.security_cli bootstrap-admin
uvicorn opencompute.coordinator.main:app --reload
```

- Health check: <http://127.0.0.1:8000/health>
- API docs are disabled by default; enable them only for local development with
  `OPENCOMPUTE_DEVELOPMENT_DOCS=true`.

Create an enrollment token with the admin credential, then run the Worker Agent;
it prompts for the token on first use. See [Coordinator setup](docs/API.md#first-time-coordinator-setup).
Loopback is the supported development setup. Do not expose this prototype to
untrusted or public networks.

### Coordinator configuration

| Environment variable | Default | Meaning |
|---|---:|---|
| `OPENCOMPUTE_HEARTBEAT_TIMEOUT_SECONDS` | `15` | Seconds without a heartbeat before a worker becomes offline |
| `OPENCOMPUTE_MONITOR_INTERVAL_SECONDS` | `5` | Seconds between offline sweeps |
| `OPENCOMPUTE_MONITOR_ENABLED` | `true` | Set to `false` to disable the monitor |
| `OPENCOMPUTE_DATABASE_PATH` | Per-user application data directory | SQLite database file |
| `OPENCOMPUTE_DATABASE_BUSY_TIMEOUT_SECONDS` | `5` | Maximum SQLite lock wait |
| `OPENCOMPUTE_ALLOWED_HOSTS` | `127.0.0.1`, `::1` | JSON array of exact Host names or IPs |
| `OPENCOMPUTE_DEVELOPMENT_DOCS` | `false` | Enable local development API docs |
| `OPENCOMPUTE_MAX_REQUEST_BODY_BYTES` | `1048576` | Request body size cap |

On Windows the default database is under `%LOCALAPPDATA%\OpenCompute\Coordinator`;
on Linux and macOS it is under `$XDG_STATE_HOME/opencompute/coordinator` (or
`~/.local/state/opencompute/coordinator` when `XDG_STATE_HOME` is unset). The
Coordinator acquires an OS lock for that database and refuses to start if
another instance already owns it. On Windows it applies and verifies a
restricted ACL; if that cannot be established it fails startup. A configured
database path must be in a dedicated directory. The database and its
`-wal`/`-shm` sidecars contain worker hardware and usage metadata.

Workers that were online before a Coordinator restart start offline. Their
next heartbeat brings them online again. For a consistent live backup, use
SQLite's backup API; do not copy only the `.sqlite3` file while the Coordinator
is running.

Example for a quick offline-detection demo:

```powershell
$env:OPENCOMPUTE_HEARTBEAT_TIMEOUT_SECONDS = "5"
$env:OPENCOMPUTE_MONITOR_INTERVAL_SECONDS = "1"
uvicorn opencompute.coordinator.main:app --reload
```

With the defaults, a worker is marked offline between 15 and 20 seconds after
its last heartbeat (timeout plus up to one sweep interval).

### Run hardware detection

```powershell
cd C:\Users\petrh\Documents\OpenCompute
.\.venv\Scripts\Activate.ps1
python -m opencompute.hardware
```

This prints a JSON snapshot of the local CPU, RAM and NVIDIA GPUs. It needs no
Coordinator, no network connection and no administrator rights. Values that
cannot be read are reported as `null` rather than guessed.

### Run the Worker Agent

With the Coordinator already running in another window:

```powershell
cd C:\Users\petrh\Documents\OpenCompute
.\.venv\Scripts\Activate.ps1
python -m opencompute.agent --worker-id pc1 --display-name "PC1" --heartbeat-interval 5
```

The agent detects this computer's hardware, registers, and keeps the worker
online until you press **Ctrl+C**. Every heartbeat also carries a live CPU, RAM
and first-GPU sample. To register once and exit:

```powershell
python -m opencompute.agent --worker-id pc1-once --once
```

### Run multiple simulated workers

With the Coordinator running on the same PC, open another terminal and run:

```powershell
python -m opencompute.simulation --workers 3
```

This starts `pc1-sim-01`, `pc1-sim-02` and `pc1-sim-03` using the regular
Worker Agent HTTP contract. They appear in the Coordinator as simulated
workers. Press **Ctrl+C** to stop the simulator and all agents it started.
Monitoring is off by default because these agents share one physical machine;
enable it with `--monitor` if you want to observe repeated host samples.

The simulation does not create virtual hardware or additional compute
capacity. Each worker reports the same host's detected hardware. The launcher
allows up to 32 workers. See [docs/WORKER_AGENT.md](docs/WORKER_AGENT.md) for
options and limitations.

Agent settings can also come from environment variables:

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
| `OPENCOMPUTE_AGENT_MONITOR_ENABLED` | `true` | Sample CPU/RAM/GPU usage on each heartbeat |
| `OPENCOMPUTE_AGENT_MAX_CPU_PERCENT` | `90` | CPU utilization above which `accepting_tasks` becomes `false` |
| `OPENCOMPUTE_AGENT_MAX_MEMORY_PERCENT` | `90` | RAM utilization limit |
| `OPENCOMPUTE_AGENT_MAX_GPU_PERCENT` | `90` | GPU utilization limit |
| `OPENCOMPUTE_AGENT_MAX_VRAM_PERCENT` | `90` | VRAM utilization limit |
| `OPENCOMPUTE_AGENT_OFFLINE_MODE` | `true` | Continue through temporary Coordinator outages |
| `OPENCOMPUTE_AGENT_OFFLINE_BUFFER_MAX_SAMPLES` | `256` | Maximum local metric samples retained |
| `OPENCOMPUTE_AGENT_OFFLINE_BUFFER_PATH` | Protected per-user state directory | Optional local metric buffer path |

Example with custom limits and monitoring disabled:

```powershell
# Stop accepting tasks above 70% CPU or 80% RAM.
python -m opencompute.agent --max-cpu-percent 70 --max-memory-percent 80

# Send heartbeats without sampling this computer.
python -m opencompute.agent --no-monitor
```

The heartbeat interval must be shorter than the Coordinator heartbeat timeout
(15 seconds by default), otherwise the worker will keep going offline.

Limits are self-imposed and advisory. A missing measurement (for example GPU
data on a machine without an NVIDIA GPU) is ignored, not treated as a violation.
The Coordinator can return an advisory worker recommendation. It does not
assign tasks, reserve capacity or throttle work.

If you do not set a worker ID, the agent generates a stable machine-specific
one such as `worker-4f2c9a1b7e30`. It is a truncated hash of a local machine
identifier, so it stays the same across restarts and does not expose the
hostname or MAC address. Two computers therefore do not collide by default. If
the ID is already registered, the agent stops instead of taking over another
worker's registration; stop the other agent or choose a different `--worker-id`.

### Run tests and lint

```powershell
.\.venv\Scripts\Activate.ps1
python -m pytest -q
ruff check .
```

To run the dependency vulnerability check locally:

```powershell
python -m pip install -r requirements-dev.txt
python -m pip_audit
```

## API documentation

See [docs/API.md](docs/API.md) for endpoints, status codes, configuration and
copy-paste PowerShell examples.

See [docs/HARDWARE_DETECTION.md](docs/HARDWARE_DETECTION.md) for how CPU, RAM
and GPU values are detected, which fields are optional, and how to interpret
the output.

See [docs/WORKER_AGENT.md](docs/WORKER_AGENT.md) for agent setup, all command
line options, failure behavior and limitations.

## Security

OpenCompute is early alpha and **not safe for real use yet**. See:

- [SECURITY.md](SECURITY.md) for the security policy, supported versions and
  how to report a vulnerability privately.
- [docs/THREAT_MODEL.md](docs/THREAT_MODEL.md) for assets, trust boundaries,
  current attack scenarios and planned mitigations.
- [docs/SECURITY_ARCHITECTURE.md](docs/SECURITY_ARCHITECTURE.md) for the
  the implemented authentication and request controls, and the remaining
  security requirements. The prototype uses distinct worker, admin and
  enrollment tokens, admin-only worker reads, single-use enrollment, revocation,
  verified HTTPS for remote Agent URLs, and protected credential storage. No
  anonymous registration or heartbeat fallback exists. Remote deployment is
  still unsupported pending deployment guidance and further validation.

Dependency vulnerabilities are checked in CI with `pip-audit`. This does not
make the project secure; it is one part of the security baseline.

## Technology evaluation

See [docs/TECHNOLOGY_EVALUATION.md](docs/TECHNOLOGY_EVALUATION.md) for the
evaluation of NVIDIA PAIR, Ollama, llama.cpp, LocalAI, exo, Petals, Ray and
Flower, including licenses, maintenance status, what we reuse, and what we build
ourselves.

## Roadmap

1. Environment setup — done
2. Coordinator — done
   - Part 1: registration and inspection — done
   - Part 2: heartbeats and offline detection — done
3. Worker agent
   - Part 1: hardware detection — done
   - Part 2: register with the Coordinator and send heartbeats — done
   - Part 3: live resource monitoring and limits — done
4. Simulation: multiple simulated workers on PC1 — done
5. Intelligent routing — done
6. Multi-computer networking — security foundation in progress; network deployment is not ready
7. AI inference (Ollama, llama.cpp, LocalAI; research exo and Petals)
8. Eco Mode: energy estimates and efficiency-aware routing
9. Dashboard

The local dashboard is available at `http://127.0.0.1:8000/dashboard` when the
Coordinator is running. It requires the admin credential for worker data and
keeps that credential in the browser page memory. A Windows launcher and build
instructions are in [docs/NETWORK_DEPLOYMENT.md](docs/NETWORK_DEPLOYMENT.md) and
`scripts/build_windows.ps1`.

## Limitations

- The registry is stored in SQLite; worker records and metrics survive restart.
- SQLite supports one Coordinator process per database. The application lock
  prevents a second instance from opening it concurrently.
- Authentication, single-use enrollment, per-worker credentials, admin-only
  reads, credential revocation, protected Agent credential files, TLS
  verification settings, request caps and rate limits are implemented.
- Certificate provisioning, a tested network deployment guide, inbound server
  header/slow-connection controls, backup/restore security procedure and an
  independent security review remain incomplete.
- Detection is sweep-based: up to one interval of delay after the timeout.
- Nothing enforces that `simulated` is truthful; any client can set it.
- Hardware detection is a one-shot snapshot. The Worker Agent separately samples
  live CPU, RAM and GPU utilization on each heartbeat; the detection module
  itself does not run background monitoring.
- Resource limits are advisory: the Coordinator records `accepting_tasks` but no
  task scheduler enforces it yet.
- Live metrics cover only the first NVIDIA GPU because the registration contract
  describes one GPU.
- A failed sample is skipped for that heartbeat rather than stopping the agent;
  the previous sample remains visible until a newer one arrives.
- During a temporary Coordinator outage, the Agent keeps running and stores a
  bounded local metrics buffer under the protected per-user Agent directory.
  The Coordinator remains unavailable during the outage; the buffer is for
  recovery and reconnect, not a second Coordinator.
- Only NVIDIA GPUs are detected. AMD and Intel GPUs are not supported yet.
- NVML (`pynvml`) is optional and not installed by default; without it the
  detector falls back to `nvidia-smi`.
- The agent reports only the first detected GPU because the Coordinator
  registration contract currently describes one GPU.
- The Coordinator cannot update hardware for an existing worker ID; use a new
  ID or restart the Coordinator if the hardware description changes.
- The agent has no daemon/service integration and runs in the foreground.
- The agent's heartbeat interval is fixed and must be shorter than the
  Coordinator timeout.
- If a worker ID is already registered, the agent stops rather than sending
  heartbeats for an ID it does not own.

## License

OpenCompute is released under the **MIT License**. See [LICENSE](LICENSE).

The MIT License allows private, commercial and open-source use, modification
and redistribution, provided the copyright notice and permission notice are
kept. The software is provided **without warranty of any kind**.

## Credits

- Created and maintained by **Jakub Hegr** ([@jakubhegr18-design](https://github.com/jakubhegr18-design)).
- Built with open-source packages including FastAPI, Uvicorn, Pydantic,
  pydantic-settings, psutil, httpx and OpenTelemetry. See
  [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) for versions, licenses and
  attribution.
- Design research references NVIDIA PAIR, Ollama, llama.cpp, LocalAI, exo,
  Petals, Ray and Flower. These projects are **not bundled** with OpenCompute
  and no source code from them has been copied into this repository.

## Third-party notices

See [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) for:

- Runtime, transitive and development dependency licenses.
- Attribution for evaluated projects.
- Trademark notices for NVIDIA, Microsoft, Python, GitHub and others.
- A non-affiliation statement regarding the Open Compute Project Foundation.
- No-warranty and limitation-of-liability statements.

## Disclaimer

This is an independent, experimental project. It is **not affiliated with,
endorsed by, or sponsored by** the Open Compute Project Foundation, NVIDIA
Corporation, Microsoft Corporation, or any other vendor. "Open Compute
Project" and "OCP" are trademarks of the Open Compute Project Foundation; this
project does not claim those marks and uses a similar name only to describe its
purpose.

OpenCompute is **not production-ready**. It has authentication and application
request guards, but certificate provisioning, server-level request limits,
backup/restore handling, and deployment validation remain incomplete. Keep the
Coordinator and Worker Agent on loopback. Do not expose them to an untrusted or
public network.

The project does not include AI model weights or datasets. You are responsible
for the models you load, the data you process, the hardware you use and your
compliance with the licenses and laws that apply to you. No performance,
energy-saving or environmental benefit is claimed or guaranteed.

This file and [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) are provided for
information only and are **not legal advice**. An open-source license and
disclaimers reduce legal risk but cannot eliminate it. If you plan to use this
project commercially, consult a qualified lawyer in your jurisdiction.
