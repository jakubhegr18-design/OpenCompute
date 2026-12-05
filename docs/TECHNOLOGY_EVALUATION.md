# Technology Evaluation

**Snapshot date:** 2026-12-04
**Scope:** technologies relevant to OpenCompute, evaluated before building the
Coordinator and worker agent.

## How this was evaluated

- Licenses and repository activity were read from the **GitHub REST API**
  (`/repos/{owner}/{repo}`) on 2026-12-04. Star counts and `pushed_at` change
  continuously; treat them as a snapshot, not a permanent fact.
- Capabilities were taken from each project's **official documentation or
  README**, not from marketing summaries.
- OpenCompute's own code was checked to avoid adding dependencies it does not
  need yet.

GitHub data at the snapshot:

| Project | Stars | License | Last push | Language | Archived |
|---|---:|---|---|---|---|
| [NVIDIA PAIR](https://github.com/NVIDIA/Personal-AI-Router) | 1,821 | Apache-2.0 | 2026-12-02 | Go | no |
| [Ollama](https://github.com/ollama/ollama) | 189,122 | MIT | 2026-12-04 | Go | no |
| [llama.cpp](https://github.com/ggml-org/llama.cpp) | 137,291 | MIT | 2026-12-04 | C++ | no |
| [LocalAI](https://github.com/mudler/LocalAI) | 50,693 | MIT | 2026-12-04 | Go | no |
| [exo](https://github.com/exo-explore/exo) | 48,693 | Apache-2.0 | 2026-11-06 | Python | no |
| [Petals](https://github.com/bigscience-workshop/petals) | 10,741 | MIT | 2024-09-07 | Python | no (stale) |
| [Ray](https://github.com/ray-project/ray) | 44,451 | Apache-2.0 | 2026-12-04 | Python | no |
| [Flower](https://github.com/adap/flower) | 7,235 | Apache-2.0 | 2026-12-04 | Python | no |

## Summary decisions

| Technology | Role in OpenCompute | Decision |
|---|---|---|
| NVIDIA PAIR | Local inference router with discovery, pairing and engine/model-aware routing | **Architectural reference and future coexistence target.** Do not fork or embed now. |
| Ollama | Local model execution | **Primary inference integration in Phase 7.** Already installed on PC1. |
| llama.cpp | Efficient CPU/GPU inference server | **Secondary Phase 7 integration.** OpenAI-compatible HTTP API. |
| LocalAI | OpenAI/Anthropic-compatible model server | **Optional Phase 7 integration.** Add only if it provides capability Ollama/llama.cpp lack. |
| exo | Multi-device model partitioning | **Research only.** Possible future backend; not a dependency. |
| Petals | P2P layer-sharded inference | **Research only.** Stale since 2024; do not depend on it. |
| Ray | Distributed task execution and scheduling | **Deferred.** Revisit only if OpenCompute outgrows a single Coordinator. |
| Flower | Federated learning framework | **Not adopted.** Concepts only; it solves a different problem. |

Foundation stack already in use: FastAPI (MIT), Pydantic and
pydantic-settings (MIT), Uvicorn (BSD-3-Clause), psutil (BSD-3-Clause), httpx
(BSD-3-Clause), pytest (MIT).
`psutil` now provides CPU and physical-RAM detection for the hardware module.
NVIDIA GPU values come from optional NVML (`pynvml`) when available, or the
`nvidia-smi` command-line tool as a fallback; neither is a Python dependency.

---

## NVIDIA PAIR (Personal AI Router)

### Capabilities and architecture

PAIR turns several machines on a local network into one endpoint for inference
requests. Per its official overview:

- Every machine runs the same software. There is **no server, controller or
  primary node**; nodes are peers.
- Nodes **discover** each other, then a user **pairs** them with a six-digit
  PIN. Discovery alone grants no trust.
- A cluster tracks which **engines** (Ollama, LM Studio, llama.cpp, vLLM) and
  **models** each node can serve.
- It exposes Ollama-compatible, OpenAI-compatible and Anthropic Messages
  compatible proxy endpoints, then routes each request to one eligible node.
- It does **not** pool GPU memory, shard a model across machines, or split one
  in-flight request across nodes.

PAIR is in beta. Public sources describe support for Windows, Linux and macOS,
with NVIDIA RTX 20-series or newer GPUs and Apple M4 or newer silicon.

### API, compatibility, maintenance, license

- HTTP proxy API compatible with existing inference clients; internal services
  communicate over JSON-RPC.
- Written in Go; desktop UI plus TUI.
- Apache-2.0, 1,821 stars, actively pushed at the snapshot.
- Beta maturity: 68 open issues at the snapshot.

### What OpenCompute should reuse

- The vocabulary: **node, cluster, engine, model, eligibility**.
- The security model: discovery does not equal trust; pairing establishes trust.
- The routing idea: filter by hardware/engine/model availability, then choose
  by current workload.
- The compatibility idea: present standard inference APIs so applications do
  not need to know OpenCompute exists.

### What OpenCompute should implement itself

- A coordinator API with explicit worker registration, heartbeats and offline
  detection for **both real and simulated** workers.
- OpenCompute-specific scheduling policies (VRAM fit, CPU/RAM headroom, energy
  preference, user limits).
- Simulation and reproducible tests.

### Why not embed PAIR now

PAIR is a peer-to-peer inference router, not a general worker-registry library.
Adopting it in Phase 2 would invert OpenCompute's architecture and add a Go
runtime plus a beta dependency before there is anything to route. It is a
future **coexistence** candidate: OpenCompute can route to PAIR-managed
endpoints, or the two can run side by side.

---

## Ollama

### Capabilities and architecture

Ollama runs and manages local models and exposes a simple HTTP API. Relevant
documented endpoints:

- `GET /api/tags` — models available locally.
- `GET /api/ps` — models currently loaded in memory.
- `POST /api/generate`, `POST /api/chat`, `POST /api/embeddings`.
- `GET /api/version`.
- OpenAI-compatible endpoints under `/v1` (documented separately by Ollama).

Ollama also supports streaming, JSON/schema output and model management
(pull/create/copy/delete).

### API, compatibility, maintenance, license

- HTTP/JSON API; official clients exist, but plain `httpx` is enough.
- MIT, 189k stars, pushed on the snapshot date; extremely active.
- Runs natively on Windows. PC1 already has version 0.40.16 with
  `qwen3.5:4b` and `llama3.1:8b`.

### What OpenCompute should reuse

- Execution of models on a single worker.
- Model inventory (`/api/tags`) and loaded-model/VRAM usage (`/api/ps`) for
  routing decisions.
- OpenAI-compatible APIs for application compatibility.

### What OpenCompute should implement itself

- Deciding **which worker** should run a request.
- Tracking worker availability and resource limits.
- Request-level policy, retries and (later) cross-worker partitioning.

### Plan

Phase 7, first integration. Do not add the Ollama Python client unless it
proves necessary; `httpx` is already a dependency. Ship no inference claims
until tested.

---

## llama.cpp

### Capabilities and architecture

`llama-server` is a C/C++ HTTP server for quantized and F16 models on CPU and
GPU. Its official server README lists:

- OpenAI-compatible chat completions, responses and embeddings routes.
- Anthropic Messages-compatible chat completions.
- Parallel decoding, continuous batching, multimodal support and tool use.
- Monitoring endpoints including `GET /health`, `GET /props`, `GET /models`
  and `GET /metrics`.

### API, compatibility, maintenance, license

- HTTP/JSON with OpenAI-style routes; easy to call from Python.
- MIT, 137k stars, pushed on the snapshot date.
- C++ builds are platform-specific; Windows binaries are available, but
  deployment is more involved than Ollama.

### What OpenCompute should reuse

- The server as an efficient inference backend for GGUF models.
- Its health/props/metrics endpoints for worker and model state.

### What OpenCompute should implement itself

- Installation/launch policy per worker, resource limits, model placement and
  routing. OpenCompute should not manage low-level inference internals.

### Plan

Phase 7, after Ollama. Prefer integrating the HTTP server over linking the
library, which keeps worker isolation and language boundaries clean.

---

## LocalAI

### Capabilities and architecture

LocalAI serves text, vision, speech, image and embedding models behind OpenAI
and Anthropic-compatible APIs. Its README describes running on a laptop, server,
container or Kubernetes, and a distributed mode that spreads models over
several machines. It does not require a GPU.

### API, compatibility, maintenance, license

- OpenAI/Anthropic-style HTTP API.
- MIT, 50.7k stars, pushed on the snapshot date.
- Broader model-type coverage than Ollama, at the cost of more moving parts.

### What OpenCompute should reuse

- Its OpenAI-compatible surface if a worker needs model types Ollama or
  llama.cpp do not cover (for example speech or image models).
- Its distributed-mode lessons, but not its orchestration.

### What OpenCompute should implement itself

- Cross-worker placement and resource-aware routing. Do not duplicate LocalAI's
  model-serving features.

### Plan

Optional Phase 7 backend, added only for a concrete missing capability. Not a
default dependency.

---

## exo

### Capabilities and architecture

exo connects devices into a cluster and partitions model layers across them
(pipeline parallelism, with tensor parallelism reported). It advertises
automatic device discovery and multiple compatible APIs, including OpenAI,
Claude and Ollama formats.

### API, compatibility, maintenance, license

- Apache-2.0 (current GitHub license), 48.7k stars, pushed 2026-11-06.
- Python; historically Apple Silicon-focused, with Linux support evolving.
- Experimental maturity; community reports setup and stability issues.

### What OpenCompute should reuse

- **Concepts:** topology-aware placement, layer sharding, API compatibility.
- Possibly a future inference backend on homogeneous hardware.

### What OpenCompute should implement itself

- The coordinator, hardware inventory, consent, limits and routing policy.
- Do not attempt to reimplement model sharding.

### Plan

Research only. Re-evaluate in Phase 7 or later, and only with a documented
hardware target (for example Apple Silicon or a specific CUDA setup). Do not
make exo a dependency of the core platform.

---

## Petals

### Capabilities and architecture

Petals runs large transformer models BitTorrent-style: volunteers host model
layers and clients connect to a swarm. It uses PyTorch and hivemind networking
rather than GGUF/llama.cpp.

### API, compatibility, maintenance, license

- Python/PyTorch API (`AutoDistributedModelForCausalLM`).
- MIT, 10.7k stars, **last push 2024-09-07** — stale for over two years at the
  snapshot.
- Public swarm reliability has been questioned in 2026 community reports.

### What OpenCompute should reuse

- Research ideas: layer sharding, peer contribution, incentive/trust problems.

### What OpenCompute should implement itself

- Everything in the core platform. Petals is not a safe dependency for a
  maintained product.

### Plan

Research only. Do not integrate; cite it when explaining distributed inference
trade-offs.

---

## Ray

### Capabilities and architecture

Ray is a general distributed compute runtime: tasks, actors, an object store,
GPU-aware scheduling, a dashboard and ML libraries (Train, Tune, Serve, Data).
It can run on a laptop or a large cluster and is widely used under vLLM and
other AI systems.

### API, compatibility, maintenance, license

- Python API; large operational surface (cluster launcher, head/worker nodes,
  dashboard, object store).
- Apache-2.0, 44.5k stars, pushed on the snapshot date.
- Mature, but a heavy dependency for a small home-lab platform.

### What OpenCompute should reuse

- Ideas: resource-aware scheduling, task/actor abstraction, failure handling.
- Potentially Ray as an **execution backend** if OpenCompute later needs
  large-scale scheduling, rather than maintaining its own.

### What OpenCompute should implement itself

- The lightweight coordinator, worker registry, consent/limits, simulation,
  energy accounting and beginner-friendly API.

### Why not now

Phase 2 needs a registry with a handful of workers. Ray would add substantial
complexity, a second scheduler and a new failure surface without solving the
current problem. Revisit only with evidence that the custom coordinator is the
bottleneck.

---

## Flower

### Capabilities and architecture

Flower is a federated learning framework. It coordinates clients that train on
local data, with a simulation runtime (using Ray) and a deployment runtime using
SuperLink/SuperNodes over TLS-enabled gRPC. It is not an inference router.

### API, compatibility, maintenance, license

- Python client/server APIs; gRPC transport; TLS support.
- Apache-2.0, 7.2k stars, pushed on the snapshot date.

### What OpenCompute should reuse

- Concepts: client lifecycle, registration, secure transport, heterogeneous
  clients, simulation versus deployment.

### What OpenCompute should implement itself

- Task assignment for inference and the associated hardware/resource model.
  Flower does not solve model placement or inference routing.

### Plan

Do not adopt. If OpenCompute ever adds federated **training**, Flower becomes a
serious candidate.

---

## What OpenCompute will implement itself

These are orchestration problems no listed project solves in the shape
OpenCompute needs:

1. A coordinator with explicit worker registration, heartbeats and
   online/offline state.
2. A hardware/resource model that distinguishes real and simulated workers.
3. Intelligent routing by VRAM fit, CPU/RAM headroom, availability, user limits
   and (later) energy preference.
4. A simulation harness for reproducible multi-worker tests.
5. Consent, quotas and task isolation with no arbitrary remote code execution.
6. Energy estimation and reporting that is clearly labelled as estimated until
   measured.

Everything else should be delegated to specialists: inference engines run
models, `psutil`/NVML read hardware, FastAPI/Pydantic validate HTTP, and a
future database handles persistence.

---

## Recommendations considered at each major stage

This section records which recommendations were actually considered, so the
decision trail is visible.

### Phase 1 — environment setup (completed)

- **Ollama:** found installed with two models. Considered for Phase 7; not
  started, because no inference work exists yet.
- **Ray / Flower / PAIR:** considered and rejected as immediate dependencies.
  The milestone is a coordinator with simulated workers, not a cluster runtime.
- **Stack:** FastAPI + Pydantic + Uvicorn + pytest, all permissively licensed
  and already working on Python 3.14.
- **Outcome:** pinned `opentelemetry-api==1.45.3` because FastAPI 0.165.1 is
  incompatible with 1.46.0. Documented in `requirements.txt`.

### Phase 2, part 1 — worker registration (completed)

- **PAIR:** considered for its node/cluster/engine/model vocabulary, trust
  boundary and eligibility filtering. Not embedded: it is a peer-to-peer
  inference router, not a registry, and is beta/Go. OpenCompute builds the
  registry but keeps PAIR-compatible concepts.
- **Ray:** considered for scheduling. Rejected for now; a dict-backed registry
  is sufficient and testable. Ray remains a future execution-backend option.
- **Flower:** considered for client lifecycle. Rejected; it targets federated
  learning, not inference routing.
- **Ollama / llama.cpp / LocalAI / exo / Petals:** no inference integration in
  this part. The `simulated` flag and hardware model are deliberately
  engine-agnostic so any of them can be attached later.
- **Decision:** no new runtime dependency. Reused FastAPI/Pydantic for HTTP and
  validation; implemented only the orchestration-specific registry, with
  storage behind a `WorkerStore` protocol for a future database.

### Phase 2, part 2 — heartbeats and offline detection (completed)

- **PAIR:** considered again for node liveness. PAIR tracks paired nodes and
  engine/model availability, but its liveness and trust model is tied to its own
  peer-to-peer Go services. There is no reusable heartbeat library to adopt.
  OpenCompute keeps the concept (nodes become ineligible when unresponsive) and
  implements the policy itself.
- **Ray:** has node liveness and resource heartbeats inside `raylet`/GCS, but
  reusing them would mean adopting the entire Ray runtime and scheduler for a
  timestamp check. Rejected for this phase.
- **Flower:** its client lifecycle and TLS transport are relevant to future
  security, but it is a federated-learning runtime, not a heartbeat service.
  Not adopted.
- **Dependencies:** none added. The monitor uses the Python standard library
  (`asyncio`, `logging`) plus the already-installed `pydantic-settings` for
  environment configuration.
- **Scalability decision:** one monitor task per Coordinator sweeps a batch of
  workers instead of creating one timer per worker. `record_heartbeat` and
  `mark_stale_offline` are atomic store operations, so a concurrent heartbeat
  cannot be overwritten by a sweep. A future SQL adapter can map these to
  indexed `UPDATE ... WHERE last_seen_at <= cutoff` statements, avoiding an
  O(n) scan in Python.
- **Decision:** extend the existing registry and store; no new framework.
  Detection latency is timeout plus up to one sweep interval, documented in the
  API reference rather than hidden.

### Phase 3, part 1 — hardware detection (completed)

- **psutil (already installed, BSD-3-Clause):** chosen for CPU counts and
  physical RAM. It replaces platform-specific code and is already pinned, so no
  dependency was added.
- **NVIDIA NVML (`pynvml`):** used only if it is already importable. It was
  **not** added as a dependency; installing a binding for one optional vendor
  would burden every deployment. Its API is isolated in
  `opencompute/hardware/gpu/nvidia.py` so it can be enabled later without
  touching the detector or models.
- **`nvidia-smi`:** chosen as the fallback because it ships with the NVIDIA
  driver, needs no Python package and exposes the same VRAM/utilization fields.
  It is called once per detection with a fixed argument list (no shell) and a
  5-second timeout.
- **Pydantic:** reused for `CpuInfo`, `MemoryInfo`, `GpuInfo` and
  `HardwareInfo`. The models are separate from Coordinator registration models
  so detected facts and worker claims cannot be confused, and no API schema had
  to change.
- **CPU name:** Windows uses the registry `ProcessorNameString` value; Linux
  uses `/proc/cpuinfo`. Platform code is confined to small helpers so a Linux
  implementation is already present rather than a rewrite.
- **AMD / Intel GPUs:** deferred. The `GpuInfo.vendor` field and `gpu/` package
  make room for new backends without changing the public model.
- **Alternatives rejected:** CUDA Python and ML frameworks are far too large for
  reading a name and two counters; WMI adds a dependency and is slower than
  `psutil`; parsing `nvidia-smi` text without a fixed query is brittle.
- **Decision:** a small, read-only, network-free module that returns `null` for
  unavailable values. No new dependency; no Coordinator changes.
- **Future:** Ollama `/api/tags` and `/api/ps`, and llama.cpp `/props` and
  `/metrics`, remain Phase 7 integration points. The Worker Agent (Phase 3.2)
  reuses this module to populate registration data; Phase 3.3 adds live sampling
  and advisory resource limits on top of it.

### Phase 3, part 2 — worker agent (completed)

- **httpx (already installed, BSD-3-Clause):** chosen as the Coordinator HTTP
  client. It was already present for tests, supports explicit timeouts and is
  easy to drive with a mock transport. No dependency was added.
- **Requests:** rejected. It would add a dependency that duplicates httpx for a
  single client use case.
- **aiohttp / async agent:** rejected. One worker agent sends one HTTP request
  every few seconds; a synchronous loop is simpler to reason about, test and
  shut down. The Coordinator remains async and handles concurrency server-side.
- **Contract reuse:** the agent imports `WorkerRegistration` and `Worker` from
  `opencompute.coordinator.models`. These are the public wire contract, not
  server internals. Reusing them avoids a second schema that could drift, while
  the agent still has no dependency on FastAPI, Uvicorn or the registry.
- **Registration/retry semantics:** network errors and 5xx responses are
  retried; 4xx responses are permanent. A 409 stops the agent because the ID is
  owned by another worker, and heartbeating it would impersonate that worker. A
  heartbeat 404 triggers immediate re-registration after a Coordinator restart.
- **Worker identity:** a shared default ID such as `pc1` would make collisions
  likely on multi-machine networks. The default is now a stable truncated hash
  of a local machine identifier, so it survives restarts, differs between
  computers and does not expose the raw identifier. `--worker-id` remains the
  explicit override.
- **Hardware mapping:** detection happens once. The agent maps the snapshot to
  the existing registration model and refuses to start if required fields are
  missing, rather than inventing values. Because that model describes one GPU,
  the first detected GPU is reported; the hardware package still exposes all
  GPUs for a future contract.
- **Scheduling and clustering:** Ray and Flower remain unnecessary. The agent is
  a client of the existing registry, not a cluster runtime.
- **Decision:** no new dependency and no Coordinator API change. The agent is a
  separate foreground package under `opencompute/agent/`.

### Phase 3, part 3 — live monitoring and limits (completed)

- **`psutil` (already installed, BSD-3-Clause):** reused for CPU and RAM
  sampling. `cpu_percent(interval=None)` reports usage since the previous call,
  and `virtual_memory()` supplies percent and used bytes. No new dependency.
- **GPU sampling:** reuses `detect_nvidia_gpus()` (NVML when available,
  `nvidia-smi` otherwise) on every heartbeat. Only the first GPU is sampled
  because the registration contract describes one GPU. Calling `nvidia-smi`
  every few seconds is acceptable at this scale and avoids keeping a driver
  handle open; it can be replaced by a persistent NVML handle if overhead
  becomes measurable.
- **Sampling location:** sampling lives in the agent, not the Coordinator. The
  Coordinator stays a storage and policy boundary with no access to worker
  hardware. Each heartbeat carries one optional `metrics` object; a bodyless
  heartbeat remains valid and backward compatible.
- **Limit evaluation:** the Coordinator compares the sample with the worker's
  declared limits and stores `accepting_tasks`. Doing this server-side keeps the
  policy consistent across agents, but the flag is advisory until task routing
  exists. Missing measurements are ignored so a machine without a GPU is not
  excluded by GPU limits.
- **Fault isolation:** each measurement is independent. A failed CPU, RAM or GPU
  read becomes `null`; an unexpected sampler exception still sends the heartbeat
  without metrics. `psutil.cpu_percent` is primed in the sampler constructor so
  the first sample is meaningful.
- **Alternatives rejected:** a Prometheus/OpenTelemetry metrics stack is too much
  operational weight for one local process; a dedicated sampling thread adds
  lifecycle complexity without a consumer that needs sub-heartbeat resolution;
  adding metrics to registration would make them stale immediately.
- **Decision:** no new dependency and no breaking API change. Resource use is
  sampled once per heartbeat and exposed as advisory state.

### Phase 4 — simulation (completed)

- **Implementation:** `python -m opencompute.simulation` runs up to 32
  concurrent simulated Worker Agents against the Coordinator using the normal
  HTTP contract. Worker IDs are distinct and all are marked `simulated: true`.
- **Decision:** no Ray or new runtime dependency. This simulates agent
  connections and heartbeats, not separate hardware or compute capacity.

### Phase 5 — intelligent routing (completed)

- **Implementation:** a read-only Coordinator recommendation filters by online
  state, advisory availability, reported CPU/RAM/VRAM fit and required tags;
  fresh load measurements rank candidates deterministically.
- **PAIR:** model/engine availability is not filtered because workers do not
  report a model or engine inventory yet.
- **Ray:** scheduling concepts only; revisit if scale demands.
- **Decision:** no task assignment, reservation, execution or ML scheduling.
  Recommendations use unverified worker reports and remain advisory.

### Phase 6 — multi-computer networking (planned)

- **PAIR:** compare its discovery + PIN pairing with OpenCompute's planned
  registration + shared secret/TLS. Consider coexistence rather than
  reimplementation.
- **Decision:** do not expose an unauthenticated Coordinator to a LAN.

### Phase 7 — AI inference (planned)

- **Order:** Ollama first (already installed), then llama.cpp server, then
  LocalAI only for missing model types.
- **exo / Petals:** research only; no core dependency.
- **Decision:** integrate over HTTP; keep engines isolated per worker; never
  claim distributed inference until measured.

### Phase 8 — Eco Mode (planned)

- **NVML / `nvidia-smi`:** measure GPU power where the driver exposes it.
- **CPU energy:** platform counters are inconsistent on Windows; estimate and
  label estimates clearly.
- **Decision:** no environmental benefit claims without measurements.

### Phase 9 — dashboard (planned)

- **Decision:** build a dashboard against the Coordinator API. PAIR's UI is not
  a reusable library, and no listed project provides OpenCompute-specific
  energy/routing views.

---

## Risks and open questions

- PAIR is beta; its API and behavior may change.
- exo's strongest support is Apple Silicon; PC1 is NVIDIA/Windows.
- Petals is stale and should not be relied on.
- Ray/Flower add operational complexity that the current milestone does not
  justify.
- Model licenses are separate from software licenses; users are responsible for
  the models they load.
- Python 3.14 is newer than the 3.12 assumed in the original plan. The current
  stack works, but every new dependency must be tested on 3.14.
- Authentication and transport security are not implemented yet. The
  Coordinator must stay bound to localhost until they are.
- Offline detection is sweep-based, so a dead worker can remain `online` for up
  to one sweep interval after the timeout. This is documented behavior, not a
  guarantee of instant detection.
- The current store is in-memory, so all worker state is lost on restart. The
  Worker Agent recovers by re-registering after a heartbeat 404, but the
  Coordinator still cannot preserve worker history across restarts.
- The Worker Agent reports one GPU because the registration contract describes
  one GPU. Multi-GPU workers need a future schema change.
- The Worker Agent has no service/daemon integration, no adaptive heartbeat
  interval and no authentication yet. It must stay on localhost or a trusted
  network until Phase 6.

## Sources

- NVIDIA PAIR overview and repository docs (Apache-2.0).
- Ollama API documentation (`docs/api.md`) and Ollama OpenAI compatibility docs.
- llama.cpp server README (`tools/server/README.md`).
- LocalAI README.
- exo README and repository metadata.
- Petals README/paper and repository metadata.
- Ray documentation and repository metadata.
- Flower documentation (runtime comparison) and repository metadata.
- GitHub REST API for stars, licenses, archive state and last-push timestamps.
