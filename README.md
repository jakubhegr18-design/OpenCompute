# OpenCompute

An open-source distributed AI computing platform that connects computers and
coordinates their computing resources for AI workloads.

> Status: **Phase 2 complete** — worker registration, heartbeats and
> online/offline detection.
> Phase 3 (the real worker agent), task routing, inference and authentication
> are **not implemented yet**. No performance or environmental benefit is
> claimed.

## Goals

- Hardware-aware task routing.
- Worker discovery and resource monitoring.
- Distributed AI inference across multiple computers.
- Integration with existing inference engines.
- An open ecosystem for developers and hardware contributors.
- Better utilization of existing hardware.

## Current milestone

The Coordinator can:

- Register a worker (real or simulated) with validated hardware data.
- Reject duplicate worker IDs with `409 Conflict`.
- Accept heartbeats and refresh `last_seen_at`.
- Mark workers offline when heartbeats stop, using a configurable timeout.
- Bring an offline worker back online when a heartbeat arrives.
- List workers, fetch one by ID, and filter by `online`/`offline`.
- Distinguish simulated workers via an explicit `simulated` flag.

Workers are held in memory for now. Storage sits behind a `WorkerStore`
interface so a database can replace it later without changing the API.

## Project structure

```text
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
tests/            # pytest unit, API and concurrency tests
docs/
  API.md                      # endpoint reference and PowerShell examples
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
uvicorn opencompute.coordinator.main:app --reload
```

- Interactive API docs: <http://127.0.0.1:8000/docs>
- Health check: <http://127.0.0.1:8000/health>

Keep it bound to `127.0.0.1` until authentication and TLS exist.

### Heartbeat configuration

| Environment variable | Default | Meaning |
|---|---:|---|
| `OPENCOMPUTE_HEARTBEAT_TIMEOUT_SECONDS` | `15` | Seconds without a heartbeat before a worker becomes offline |
| `OPENCOMPUTE_MONITOR_INTERVAL_SECONDS` | `5` | Seconds between offline sweeps |
| `OPENCOMPUTE_MONITOR_ENABLED` | `true` | Set to `false` to disable the monitor |

Example for a quick offline-detection demo:

```powershell
$env:OPENCOMPUTE_HEARTBEAT_TIMEOUT_SECONDS = "5"
$env:OPENCOMPUTE_MONITOR_INTERVAL_SECONDS = "1"
uvicorn opencompute.coordinator.main:app --reload
```

With the defaults, a worker is marked offline between 15 and 20 seconds after
its last heartbeat (timeout plus up to one sweep interval).

### Run tests and lint

```powershell
.\.venv\Scripts\Activate.ps1
python -m pytest -q
ruff check .
```

## API documentation

See [docs/API.md](docs/API.md) for endpoints, status codes, configuration and
copy-paste PowerShell examples.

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
3. Worker agent: hardware detection, heartbeats, resource limits — not started
4. Simulation: multiple virtual workers on PC1
5. Intelligent routing
6. Multi-computer networking
7. AI inference (Ollama, llama.cpp, LocalAI; research exo and Petals)
8. Eco Mode: energy estimates and efficiency-aware routing
9. Dashboard

## Limitations

- The registry is in-memory; restarting the Coordinator loses all workers.
- There is no authentication or transport encryption yet.
- Detection is sweep-based: up to one interval of delay after the timeout.
- Nothing enforces that `simulated` is truthful; any client can set it.
- No hardware metrics are collected yet; Phase 3 adds them.

## License

To be decided.
