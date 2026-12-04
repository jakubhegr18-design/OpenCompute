# OpenCompute

An open-source distributed AI computing platform that connects computers and
coordinates their computing resources for AI workloads.

> Status: **Phase 2, part 1** — worker registration and inspection.
> Heartbeats, offline detection, task routing, inference and authentication are
> **not implemented yet**. No performance or environmental benefit is claimed.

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
- List all workers and fetch one by ID.
- Distinguish simulated workers via an explicit `simulated` flag.

Workers are held in memory for now. Storage sits behind a `WorkerStore`
interface so a database can replace it later without changing the API.

## Project structure

```text
opencompute/
  coordinator/
    api.py        # HTTP routes (registration, listing, detail)
    main.py       # FastAPI application factory
    models.py     # Pydantic request/response models and validation
    registry.py   # registration business logic
    store.py      # WorkerStore protocol + in-memory implementation
tests/            # pytest unit and API tests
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

### Run tests and lint

```powershell
.\.venv\Scripts\Activate.ps1
python -m pytest -q
ruff check .
```

## API documentation

See [docs/API.md](docs/API.md) for endpoints, status codes and copy-paste
PowerShell examples.

## Technology evaluation

See [docs/TECHNOLOGY_EVALUATION.md](docs/TECHNOLOGY_EVALUATION.md) for the
evaluation of NVIDIA PAIR, Ollama, llama.cpp, LocalAI, exo, Petals, Ray and
Flower, including licenses, maintenance status, what we reuse, and what we build
ourselves.

## Roadmap

1. Environment setup — done
2. Coordinator — in progress
   - Part 1: registration and inspection — done
   - Part 2: heartbeats and offline detection — next
3. Worker agent: hardware detection, heartbeats, resource limits
4. Simulation: multiple virtual workers on PC1
5. Intelligent routing
6. Multi-computer networking
7. AI inference (Ollama, llama.cpp, LocalAI; research exo and Petals)
8. Eco Mode: energy estimates and efficiency-aware routing
9. Dashboard

## License

To be decided.
