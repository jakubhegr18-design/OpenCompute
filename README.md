# OpenCompute

An open-source distributed AI computing platform that connects computers and
coordinates their computing resources for AI workloads.

> Status: **Phase 1 (environment setup)** — early development. Nothing is
> production-ready yet, and no performance or environmental benefit is claimed.

## Goals

- Hardware-aware task routing.
- Worker discovery and resource monitoring.
- Distributed AI inference across multiple computers.
- Integration with existing inference engines.
- An open ecosystem for developers and hardware contributors.
- Better utilization of existing hardware.

## Current setup

- **Coordinator** will initially run on PC1 (Windows 11).
- **Workers** register with the Coordinator, send heartbeats, and report
  CPU, RAM, GPU and VRAM. Simulated workers will be clearly distinguished from
  real computers.
- Additional computers may join later over a local network or Wi-Fi.

## Development environment

- Python 3.14 (virtual environment in `.venv`)
- FastAPI + Uvicorn for the Coordinator API
- pytest for tests

### Setup (Windows PowerShell)

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

### Run tests

```powershell
.\.venv\Scripts\Activate.ps1
python -m pytest
```

## Roadmap

1. Environment setup (in progress)
2. Coordinator: registration, heartbeats, monitoring, offline detection
3. Worker agent: hardware detection, heartbeats, resource limits
4. Simulation: multiple virtual workers on PC1
5. Intelligent routing
6. Multi-computer networking
7. AI inference (Ollama, llama.cpp, LocalAI; research exo and Petals)
8. Eco Mode: energy estimates and efficiency-aware routing
9. Dashboard

## License

To be decided.
