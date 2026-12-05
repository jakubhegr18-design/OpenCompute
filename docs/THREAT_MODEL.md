# OpenCompute Threat Model

## Status and scope

This threat model describes OpenCompute as implemented through **Phase 3.3**
(commit `94b5e2b`). Phase 3.4 adds security documentation and a CI dependency
audit; it does not change runtime behaviour, authentication or encryption. This
is a living document and will change as the project grows.

- **Scope:** the Coordinator HTTP API, the Worker Agent, hardware detection,
  resource sampling and the repository/tooling around them.
- **Not in scope:** the operating system, local malware, physical access,
  network infrastructure, and vulnerabilities inside third-party dependencies
  (those should be reported upstream).
- **Method:** review of the current source code and documentation. This is not a
  penetration test, a code audit by a third party, or a security certification.

OpenCompute is **not secure today**. This document separates protections that
exist from protections that are only planned.

## Current architecture (summary)

- The Coordinator is a FastAPI application that stores workers **in memory**.
- Workers register over HTTP, send periodic heartbeats, and may optionally send
  CPU, RAM and first-GPU utilization samples.
- The Worker Agent runs in the foreground, detects hardware once, registers,
  and sends heartbeats.
- Resource limits are **advisory**: the Coordinator computes `accepting_tasks`,
  but nothing schedules or throttles tasks.
- **There is no task execution, no inference, no sandbox and no file-transfer
  feature.** This is the most important current safety property.
- There is **no authentication, authorization, encryption or audit log**.
- The API is intended to run on `127.0.0.1` only. That is a documented default,
  not something the application enforces.

## Assets to protect

| Asset | Why it matters |
|---|---|
| Worker hardware | CPU, RAM, GPU, VRAM, disk, network and power belong to the owner |
| Owner's foreground work and OS | Resource use or compromise could disrupt the machine |
| Prompts, model inputs and outputs | Sensitive user data once inference exists |
| Files and credentials on worker machines | Must never be reachable by tasks |
| Worker and Coordinator identity | Used for routing and, later, authorization |
| Registry integrity | False workers or metrics corrupt routing decisions |
| Availability of the Coordinator | A flooded or crashed Coordinator stops the network |
| Project reputation and contributor liability | Abuse or breaches affect real people |
| Logs and configuration | May contain identifiers or future secrets |

## Trust boundaries

1. **User / browser → Coordinator.** Currently no authentication. Anything that
   can reach the port can call every endpoint.
2. **Coordinator → Worker Agent.** Currently no authentication and no transport
   encryption. The agent sends registration data and metrics to whatever URL it
   is configured with.
3. **Worker Agent → local OS and subprocesses.** The agent runs with the
   invoking user's privileges and calls `nvidia-smi` via `PATH`.
4. **Worker Agent → future task/inference sandbox.** Does not exist yet. It must
   be an isolation boundary before any task execution is added.
5. **Task submitter → Coordinator → Worker.** Does not exist yet. It will need
   identity, authorization and abuse controls.
6. **Administrator → configuration and secrets.** No secret storage design
   exists yet.

## Potential attackers

- An unauthenticated network scanner or curious user on the same LAN.
- A malicious or compromised worker.
- A malicious or compromised Coordinator.
- A malicious task submitter (future).
- A local unprivileged user on a shared machine.
- A compromised dependency or supply-chain attacker.
- An automated bot or crawler.
- A malicious web page attempting DNS rebinding against a localhost service.

## Existing protections (implemented)

These are real, current protections. None of them authenticate a caller.

| Protection | Where | Limitation |
|---|---|---|
| Strict request validation | Pydantic models with `extra="forbid"`, bounded fields | Does not prove who sent the request |
| Worker ID format restriction | `WORKER_ID_PATTERN` | Prevents path/log injection, not impersonation |
| Duplicate ID rejection | `409 Conflict` on registration | Prevents silent overwrite; enables ID squatting |
| Agent stops on `409` | Worker Agent startup | Prevents accidental takeover, not intentional impersonation |
| Stable hashed default worker ID | `machine_id.py` | Better privacy than hostname/MAC, but not a secret |
| Read-only hardware detection | `opencompute/hardware` | Self-reported data can still be false |
| Fault-isolated sampling | `ResourceSampler` | Failed reads become `null`; values are unverified |
| Request timeouts and typed errors | Agent HTTP client | No authentication, no certificate pinning |
| Thread-safe in-memory store | Coordinator | Data is lost on restart; no audit trail |
| Localhost documentation | README and docs | Not enforced by application code |
| Secret file exclusions | `.gitignore` | No automated secret scanning is bundled |
| Dependency pinning | `requirements.txt`, `requirements.lock.txt` | No hash pinning; CVE scanning is CI-only (Phase 3.4) |

## Current attack scenarios

Priorities assume the service is reachable by the attacker. On a true
single-user localhost, several become low likelihood but are still relevant to
malicious local processes or DNS rebinding.

| # | Scenario | Status | Impact | Existing protection | Missing protection | Priority |
|---|---|---|---|---|---|---|
| 1 | **Unauthorised worker registration.** Anyone reachable posts a new worker to `/api/v1/workers`. | Current vulnerability | Registry pollution, misleading future routing, resource waste | Schema validation, duplicate check | Authentication, authorization, quotas, rate limits | **Critical if exposed; High on localhost** |
| 2 | **Unauthorised heartbeats.** An attacker posts to `/api/v1/workers/{id}/heartbeat`. | Current vulnerability | Keeps a dead worker "online", injects false metrics, flips `accepting_tasks` | None | Per-worker authentication, replay protection | **Critical if exposed** |
| 3 | **Worker identity squatting.** An attacker registers a legitimate worker ID first. | Current vulnerability | The real agent exits on `409`; denial of service | Agent stops safely on conflict | Authenticated identity binding, ownership proof | **High** |
| 4 | **Untrusted Coordinator.** The agent is pointed at a malicious URL. | Current vulnerability | Hardware and utilization data disclosed; future task injection | Operator chooses the URL; no redirects by default | Coordinator identity pinning, TLS, mutual authentication | **High** |
| 5 | **Worker data disclosure.** Anyone reachable lists workers and reads hardware/metrics. | Current vulnerability | Exposure of machine details and usage patterns | None beyond reachability | Authentication, field minimization, access control | **High if exposed** |
| 6 | **Registry exhaustion.** An attacker registers unlimited fake workers. | Current vulnerability | Coordinator memory exhaustion and denial of service | Per-field size limits only | Max worker count, rate limits, retention policy | **High** |
| 7 | **Malicious future workloads.** A task executes arbitrary code on a worker. | **Future architectural risk** (no tasks yet) | Remote code execution, data theft, lateral movement | Task execution does not exist | Strict task schema, local policy check, sandbox | **Critical before tasks** |
| 8 | **Resource exhaustion.** A task consumes all CPU/RAM/GPU or disk. | **Future architectural risk** (no tasks yet); current limits are advisory | Host freeze, data loss, owner disruption | Live sampling and advisory `accepting_tasks` | Local enforcement, quotas, timeouts, watchdogs | **Critical before tasks** |
| 9 | **Prompt and model-data exposure.** Prompts or outputs leak via logs, storage or another tenant. | **Future architectural risk** (no inference yet) | Privacy breach, IP leakage | None; not collected today | No prompt logging by default, encryption, retention limits, tenant isolation | **High before inference** |
| 10 | **Compromised worker attempts lateral movement.** A worker is used as a pivot. | **Future architectural risk** (no tasks yet) | Access to other machines and data | No task execution currently | Network isolation, least privilege, sandbox, egress control | **Critical before tasks** |
| 11 | **DNS rebinding against localhost.** A malicious web page reaches the local Coordinator. | Current vulnerability | API actions from a browser origin | CORS is not enabled (partial accidental protection) | Host-header allowlist, authentication, CSRF design | **High on localhost** |
| 12 | **Oversized request body.** Large JSON bodies exhaust memory/CPU. | Current vulnerability | Denial of service | Field-level Pydantic bounds | Application/proxy body-size limit, rate limiting | **Medium** |
| 13 | **PATH hijack of `nvidia-smi`.** A local attacker replaces the binary. | Current vulnerability | Code execution as the agent user | Fixed argument list, no shell, timeout | Absolute path, least privilege, NVML | **Medium** |
| 14 | **Proxy/CA environment interception.** `httpx` honors environment proxy and CA settings. | Current vulnerability | Traffic redirection or false trust | Default TLS verification when HTTPS is used | `trust_env=False` where appropriate, pinned CA/key | **Medium** |
| 15 | **Dependency compromise.** A pinned package is malicious or vulnerable. | Current vulnerability | Supply-chain compromise | Version pinning; CI `pip-audit` added in Phase 3.4 | SBOM, dependency review process, hash pinning | **High** |
| 16 | **No audit or revocation.** A compromised worker cannot be cleanly removed. | Current gap | Cannot detect or contain an incident | Basic application logs only | Audit log, revocation, incident response | **High before network** |

### Realistic examples

- A user on the same Wi-Fi scans port 8000, registers `fake-worker-01`, and the
  Coordinator later reports it as available.
- An attacker who knows a worker ID sends heartbeats with low usage so the
  worker appears available while it is actually busy.
- An attacker registers a real worker's ID before the owner starts the agent;
  the owner sees `409` and must investigate.
- A malicious page rebinds a hostname to `127.0.0.1` and calls the API from the
  user's browser.
- The agent is configured with an HTTP URL controlled by an attacker, which
  collects hardware and metrics.

## Future risks: task execution and inference

Task execution does not exist today, so these are **architectural risks**, not
current vulnerabilities. They become critical as soon as tasks are added.

- The Coordinator must assign **authorized tasks**, not arbitrary commands.
- The Worker Agent must independently validate every task against the owner's
  local policy before doing anything.
- There must be no free-form shell command field and no unrestricted file path.
- Task schemas must forbid unknown fields and enforce size, time and resource
  bounds.
- Workloads must run in a sandbox (unprivileged user, read-only filesystem,
  isolated working directory, no host network by default, timeouts, output
  limits, process-tree kill).
- The Coordinator must never be able to override the worker owner's policy.
- The owner must always be able to pause, stop and disconnect immediately.
- Prompts, model inputs, outputs and files must not be logged by default and
  must be protected in transit and at rest.

## Planned mitigations

Everything in this table except the Phase 3.4 CI dependency audit is **not
implemented yet**. These controls are ordered to match the security roadmap and
must not be described as current protections.

| Control | Status | Depends on |
|---|---|---|
| Host-header allowlist / loopback enforcement | Planned | None |
| CI dependency audit and security hygiene | **CI audit added in Phase 3.4; other hygiene controls still planned** | None |
| Per-worker cryptographic identity and revocation | Planned | Security docs and CI |
| TLS and Coordinator identity pinning | Planned | Worker authentication |
| Explicit join consent, pause/resume, emergency stop | Planned | Worker identity |
| Locally enforced resource limits and overload rejection | Planned | Consent and task design |
| Strict task schema, local policy and sandbox | Planned | All of the above |
| Privacy notice, retention policy and log redaction | Planned | Authentication and storage design |
| Accounts, quotas, rate limiting and abuse handling | Planned | Persistent storage and auth |
| Audit logging and incident response | Planned | Authentication |

## Current residual risk statement

OpenCompute is acceptable only as a **single-user prototype on localhost or a
trusted, isolated network**. It should not be exposed to a LAN, the internet or
untrusted users, and it must not execute third-party workloads until
authentication, local consent, enforcement and isolation exist.

This document does not claim that OpenCompute is secure, nor that the listed
mitigations will eliminate risk. No security assessment can guarantee the
absence of vulnerabilities.
