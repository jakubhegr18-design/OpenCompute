# OpenCompute Threat Model

## Status and scope

This threat model describes the current code through **Phase 2B.1 SQLite
worker persistence**, plus the existing Worker Agent and hardware detection.
SQLite worker records are implemented; the security architecture's credential,
enrollment, TLS, authorization, audit and restore controls remain unimplemented.
This is a living document and will change as the project grows.

The proposed security architecture is documented in
[`docs/SECURITY_ARCHITECTURE.md`](SECURITY_ARCHITECTURE.md). It is a design
document, not an implemented control set.

The architecture was revised after a read-only review to resolve contradictions
and define the first implementation. The revision specifies distinct worker,
admin and enrollment token types; one authentication dispatcher; admin-only
worker reads; generic `401` handling; no automatic worker credential expiry;
atomic single-use enrollment; SQLite transactions and migrations; backup/restore
as a security event; bounded audit logging; platform-specific credential-file
protection; explicit `httpx` hardening; and a breaking migration away from
anonymous registration. **None of these controls is implemented today.**

- **Scope:** the Coordinator HTTP API, the Worker Agent, hardware detection,
  resource sampling and the repository/tooling around them.
- **Not in scope:** the operating system, local malware, physical access,
  network infrastructure, and vulnerabilities inside third-party dependencies
  (those should be reported upstream).
- **Method:** review of the current source code and documentation. This is not a
  penetration test, a code audit by a third party, or a security certification.

OpenCompute is **not secure today**. This document separates:

- **current vulnerabilities** that are exploitable when the service is
  reachable,
- **current architectural weaknesses** that block safe growth but are not
  directly exploitable by themselves,
- **future risks** that become critical when a feature such as task execution is
  added,
- **existing protections** that are implemented today,
- **planned mitigations** that are designed but not implemented.

## Current architecture (summary)

- The Coordinator is a FastAPI application that stores workers in SQLite with a
  versioned schema, a single-process lock and WAL mode.
- Workers register over HTTP, send periodic heartbeats, and may optionally send
  CPU, RAM and first-GPU utilization samples.
- The Worker Agent runs in the foreground, detects hardware once, registers,
  and sends heartbeats.
- Resource limits are **advisory**: the Coordinator computes `accepting_tasks`,
  but nothing schedules or throttles tasks.
- **There is no task execution, no inference, no sandbox and no file-transfer
  feature.** This is the most important current safety property.
- There is **no authentication, authorization, encryption or audit log**.
- There is **no enrollment process and no worker credential**. A worker ID is an
  identifier, not a secret.
- There is **no token-type model**. Worker, admin and enrollment credentials do
  not exist, so there is nothing to keep separate.
- There are **no admin-only read endpoints**; listing and detail routes are
  public.
- Worker records persist across restart, but there is **no worker credential or
  authenticated identity**. Workers are marked offline at startup and the
  current unauthenticated heartbeat can bring them online again.
- There is **no credential file on the Agent**, no backup/restore security
  policy, and no migration path away from anonymous registration.
- There is **no rate limiting, request body size limit, or Host-header
  allowlist**.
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
| SQLite worker store with a process lock | Coordinator | Protects worker persistence; has no authentication or audit trail |
| Localhost documentation | README and docs | Not enforced by application code |
| Secret file exclusions | `.gitignore` | No automated secret scanning is bundled |
| Dependency pinning | `requirements.txt`, `requirements.lock.txt` | No hash pinning; CVE scanning is CI-only (Phase 3.4) |
| No task execution or remote command surface | Entire project | Keeps current impact low; does not fix identity or availability |
| GitHub secret scanning and push protection | Repository settings | Repository hygiene, not runtime protection |
| No CORS middleware | Coordinator app | Accidental partial browser protection; not a security control |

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
| 16 | **No audit or revocation.** A compromised worker cannot be cleanly removed. | Current architectural weakness | Cannot detect or contain an incident | Basic application logs only | Audit log, revocation, incident response | **High before network** |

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

## Phase 3.4 Part 2 architecture review findings

The architecture review verified the current implementation and produced the
proposed design in [`docs/SECURITY_ARCHITECTURE.md`](SECURITY_ARCHITECTURE.md).
That document is a design, not an implementation. The findings below explain
what is exploitable today, what is a structural weakness, and what becomes
dangerous only when task execution is added.

### Revision decisions reflected in the architecture

These are approved design decisions, not implemented controls:

- **Three token types.** Worker, admin and enrollment tokens have distinct
  prefixes and separate storage. One authentication dispatcher rejects
  cross-role use with a generic `401`.
- **Enrollment.** At least 256 bits of randomness, approximately 15 minutes of
  life, single-use, and bound to the expected worker ID for real workers.
  Consumption and worker/credential creation or replacement are atomic. A worker
  with an active credential cannot be enrolled again (`409`). Re-enrollment is
  allowed only for an existing worker with no active credential: the token
  replaces the revoked or absent credential and reactivates that worker without
  creating a duplicate row. A lost credential response therefore requires
  administrator revocation and a new token bound to the same worker ID.
- **Worker credentials.** Opaque bearer tokens with at least 256 bits of
  randomness, stored only as SHA-256 hashes. No automatic expiry in v1;
  revocation plus deliberate re-enrollment is the lifecycle.
- **Admin credential.** One opaque admin token in v1 with documented bootstrap,
  protected storage, offline recovery and rotation. Named multi-admin identities
  and individual attribution are deferred.
- **Reads are admin-only in v1.** Workers cannot read their own records; the
  agent only registers and heartbeats.
- **Authentication order and status.** Authenticate, then authorize, then
  resolve the resource. Unknown, invalid, revoked and wrong-role credentials
  return generic `401`. `404` is used only after successful authentication when
  the worker record is missing, and is treated as a data-integrity incident.
- **Database loss.** Missing credentials produce `401`; the agent stops and
  requires deliberate re-enrollment. Re-enrollment replaces the credential on the
  existing worker record rather than creating a duplicate. A heartbeat `404` no
  longer triggers anonymous re-registration.
- **Persistence.** Versioned SQLite migrations, foreign keys, uniqueness
  constraints, `BEGIN IMMEDIATE` for security-sensitive writes, WAL with a
  documented single-process model, and fail-closed startup after corruption or
  migration failure.
- **Backup and restore.** Restoring an old database is a security event:
  revoke all worker credentials and unused enrollment tokens, rotate the admin
  token, and require re-enrollment. Worker records are retained; re-enrollment
  replaces the revoked credential on the existing record. An old backup must not
  resurrect revoked credentials.
- **Audit.** Log failures and state transitions, not every successful heartbeat;
  bound retention; redact secrets. SQLite audit tables are not tamper-proof
  against a privileged machine owner.
- **Agent credential storage.** Platform-specific file permissions, atomic
  writes, no argv/log/environment exposure. OS keyring and DPAPI are deferred.
- **TLS.** Plain HTTP only for literal loopback (`127.0.0.1`, `::1`); verified
  HTTPS elsewhere; hostname/SAN verification; `trust_env=False`; explicit trust
  configuration; redirects disabled; no `verify=False`.
- **Migration.** A deliberate breaking change with no anonymous fallback.
  Existing agents must be upgraded and enrolled in a coordinated sequence.
- **Rate limits and local policy.** Rate limits and request limits are planned,
  not implemented; provisional values require testing. GPU/VRAM enforcement is
  platform-dependent, and future task execution must refuse work whose limits
  cannot be enforced.

### Confirmed current vulnerabilities

These are exploitable today when the Coordinator is reachable by an attacker.
On a true single-user localhost, the likelihood is lower, but malicious local
processes and DNS rebinding still matter.

1. **Open registration.** Anyone can create a worker record.
2. **Open heartbeats.** Anyone can keep a worker online or inject false metrics.
3. **Public listing and detail.** Anyone can read hardware, metrics, limits and
   timestamps.
4. **No Coordinator identity verification.** The agent accepts whatever
   certificate/HTTP endpoint it is configured with; there is no pinning.
5. **Plain HTTP is allowed.** Non-loopback traffic can be read or modified.
6. **Worker ID is claimable.** It is an identifier, not a credential.
7. **No rate limiting, body size limit, or Host-header allowlist.** Flooding,
   memory exhaustion and DNS rebinding are easier.
8. **Public API documentation.** `/docs`, `/redoc` and `/openapi.json` are
   reachable by default.

### Current architectural weaknesses

These are not directly exploitable by themselves, but they block safe growth.

- **No ownership model.** There is no concept of a worker owner or an
  administrator role.
- **No revocation.** A compromised worker cannot be cleanly removed.
- **Advisory limits only.** The Coordinator records `accepting_tasks`, but
  nothing enforces CPU, RAM, GPU or time limits.
- **No credentials or ownership model.** Worker records persist, but a worker ID
  is not proof of identity and the API remains unauthenticated.
- **`httpx` trusts environment settings by default.** Proxy and CA environment
  variables can change where traffic goes or what is trusted.
- **Hardware detection invokes `nvidia-smi` through `PATH`.** A local attacker
  can replace the binary.
- **No maximum worker count.** The persistent registry can grow without bound.
- **No admin surface.** There is no safe way to create enrollment tokens,
  revoke workers, or inspect audit events.
- **No authentication-failure audit trail.** Only basic application logs exist,
  so incidents cannot be reconstructed from structured events.
- **Heartbeat identity is unauthenticated.** Persistence prevents worker
  records from disappearing on restart, but the current Agent can still
  re-register after `404` without proving ownership.
- **CORS is not enabled.** This gives accidental partial browser protection, but
  it is not a designed security control.

### Consequence: stolen worker credential

A worker credential does not exist yet, so this is a **future risk** that
becomes real when credentials are implemented.

If a worker credential is stolen:

- An attacker can send heartbeats as that worker, keep it online, inject false
  metrics, and flip `accepting_tasks`.
- The attacker can use any worker-scoped endpoint that the credential authorizes.
- The attacker cannot use it to authenticate as a different worker, because the
  proposed design binds the credential to one worker ID.
- The attacker cannot use it on admin-only endpoints; worker tokens are a
  distinct type and cross-role use is rejected with `401`.
- The attacker cannot wait for automatic expiry, because v1 worker credentials do
  not expire. Revocation, followed by deliberate re-enrollment, is the primary
  containment mechanism.
- Re-enrollment uses the existing worker record and replaces the revoked
  credential; it does not let the attacker take over a worker that still has an
  active credential (`409`).
- Worker credential rotation is deferred, so revocation and re-enrollment are the
  practical recovery path.
- TLS does not help once the token is stolen, and a bearer token can be replayed
  until it is revoked.
- A stolen local credential file is the most likely path on a compromised
  machine. Hashing at rest on the Coordinator does not protect the Agent's local
  copy.

The current equivalent is worse: no credential is needed at all to send a
heartbeat or register a fake worker.

### Consequence: compromised Coordinator machine

The Coordinator is a high-value target. A compromised Coordinator can:

- Read every worker's hardware, metrics, limits, status and timestamps.
- Create enrollment tokens and enroll new workers.
- Revoke legitimate workers.
- Impersonate the Coordinator to agents and collect data.
- Observe credentials when they are presented, before hashing.
- Tamper with audit records unless they are protected externally.
- In a future task system, attempt to send malicious tasks.

TLS does not protect against a compromised endpoint. Proposed mitigations
include local policy that the Coordinator cannot override, sandboxing, least
privilege, external audit storage, backups, and monitoring. None of these is
implemented today.

### Consequence: lost or stolen database

If the SQLite database is lost, stolen or restored from an old backup:

- Worker records, credential hashes, enrollment tokens and audit events may be
  lost or stale.
- Agents whose credentials are no longer present receive `401` and stop.
- Every affected worker must be deliberately re-enrolled by an administrator.
  Re-enrollment replaces the credential on the existing worker record; it does
  not create a duplicate worker.
- There is no automatic anonymous recovery, because that would defeat
  authentication.
- A stolen database contains hashes, not plaintext credentials, but metadata
  such as worker IDs, hardware descriptions and audit events may be exposed.
- A stolen database does **not** directly reveal the admin token, but a
  compromised Coordinator process could observe it before hashing.

**Restoring an old backup is a security event.** An old backup can resurrect a
credential or enrollment token that was revoked or consumed after the backup was
taken. The proposed policy is to revoke all worker credentials and unused
enrollment tokens after restoration, rotate the admin credential, and require
deliberate re-enrollment. Worker records are retained so re-enrollment replaces
the revoked credential rather than duplicating the worker. Backups must use
SQLite's supported mechanisms and account for WAL consistency; copying only a
live `.db` file is not sufficient.

Worker data now persists across restart, but there are no credentials to revoke
and no authenticated recovery flow. The Agent still re-registers automatically
after a heartbeat `404` in this phase.

### Consequence: malicious local process

A malicious local process running as the same user can:

- Read the credential file if file permissions do not prevent it.
- Read logs and configuration.
- Send heartbeats as the worker.
- Tamper with the agent process or its files.
- Influence hardware detection, including `nvidia-smi` lookup through `PATH`.

The security policy treats an already-compromised local machine as out of scope
for guarantees, but the consequences still matter. Proposed mitigations include:

- Windows ACLs restricting the credential file to the agent account; `os.chmod`
  alone is not a Windows ACL.
- Linux/macOS directory mode `0700` and file mode `0600`, owned by the agent
  account.
- Atomic credential writes using a temporary file in the same directory.
- No credentials in command-line arguments, logs, exception messages or ordinary
  environment variables.
- Backup and roaming-profile exclusions, or protection of those backups.
- Per-worker revocation, running the agent as a dedicated low-privilege user, and
  monitoring.

OS keyring and Windows DPAPI are deferred. File permissions reduce risk; they do
not eliminate local compromise. Hashing a credential on the Coordinator does not
protect the Agent's local copy.

### What is not a current vulnerability

The following are **future risks**, not current vulnerabilities, because the
corresponding feature does not exist:

- Remote code execution through a task.
- Sandbox escape.
- Prompt or model-output leakage.
- Lateral movement from a worker through a task.
- Resource exhaustion caused by a malicious task.

The absence of task execution is currently the strongest safety property.
It must not be weakened before local policy, sandboxing, resource enforcement
and audit logging exist.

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

Everything in this table except worker-only SQLite persistence and the Phase
3.4 CI dependency audit is **not implemented yet**. The design is documented in
[`docs/SECURITY_ARCHITECTURE.md`](SECURITY_ARCHITECTURE.md), but a design is not
a control. These entries must not be described as current protections.

| Control | Status | Depends on |
|---|---|---|
| Distinct worker/admin/enrollment token types and dispatcher | Required for v1; not implemented | Credential primitives |
| Short-lived, single-use, worker-ID-bound enrollment | Required for v1; not implemented | SQLite and credential primitives |
| Atomic enrollment, re-enrollment and lost-response recovery | Required for v1; not implemented | SQLite transactions |
| Per-worker opaque credentials, SHA-256 hashing and revocation | Required for v1; not implemented | Enrollment and storage |
| Admin token bootstrap, protected storage, offline recovery and rotation | Required for v1; not implemented | Persistent storage |
| Admin-only worker reads in v1 | Required for v1; not implemented | Admin authentication |
| Generic `401` policy and authenticate-authorize-resolve ordering | Required for v1; not implemented | Authentication dispatcher |
| SQLite worker schema, migrations, transactions, single-process lock and fail-closed startup | Implemented for workers in Phase 2B.1; credential/enrollment/audit schema remains | Extend storage for security v1 |
| Backup/restore security procedure | Required for v1; not implemented | Persistence |
| Platform-specific credential-file permissions and atomic writes | Required for v1; not implemented | Agent storage |
| TLS verification, SAN/hostname checks, `trust_env=False`, redirects off, TLS or OS-protected IPC on reverse-proxy backend | Required for v1; not implemented | Worker authentication and configuration |
| Literal-loopback HTTP exception; `http://localhost` rejected | Required for v1; not implemented | Configuration validation |
| Audit of failures and state transitions with bounded retention | Required for v1; not implemented | Authentication and storage |
| Breaking migration away from anonymous registration | Required for v1; not implemented | Coordinator and Agent release |
| Rate limits, body limits, maximum worker count and trusted-proxy rules | Planned; not implemented | Authentication and storage |
| Host-header allowlist | Planned; not implemented | None |
| Local policy, pause and emergency stop | Planned; not implemented | Task design |
| Locally enforced resource limits and overload rejection | Planned; not implemented | Task design and platform support |
| Strict task schema, local policy and sandbox | Planned; not implemented | All of the above |
| Worker credential rotation and automatic expiry | Deferred / optional | Not in v1 |
| Named multi-admin identities and attribution | Deferred / optional | Not in v1 |
| Mutual TLS for workers | Deferred / optional | Not in v1 |
| OS keyring, Windows DPAPI and equivalent secret stores | Deferred / optional | Not in v1 |
| Request signing, credential pepper and external tamper-evident audit | Deferred / optional | Not in v1 |
| CI dependency audit and security hygiene | **CI audit added in Phase 3.4; other hygiene controls still planned** | None |

"Required for v1" means an approved requirement, not an implemented control.
"Planned" means a later phase. "Deferred / optional" means it is not promised.
None of these statuses makes the current prototype safer.

## Current residual risk statement

OpenCompute is acceptable only as a **single-user prototype on localhost or a
trusted, isolated network**. It should not be exposed to a LAN, the internet or
untrusted users, and it must not execute third-party workloads until
authentication, local consent, enforcement and isolation exist.

The revised Phase 3.4 Part 2A architecture document does not change this
statement. It records what should be built; it does not make the current
prototype safer.

This document does not claim that OpenCompute is secure, nor that the listed
mitigations will eliminate risk. No security assessment can guarantee the
absence of vulnerabilities.
