# OpenCompute Threat Model

## Status and scope

This threat model describes the current code through **Phase 6 security
foundation work**, including SQLite persistence, role-separated authentication,
enrollment, revocation, request guards, rate limits, audit records, the Worker
Agent and advisory routing. It is a living document and will change as the
project grows.

The proposed security architecture is documented in
[`docs/SECURITY_ARCHITECTURE.md`](SECURITY_ARCHITECTURE.md). It is a design
document, not an implemented control set.

Current code implements role-separated worker, admin and enrollment tokens;
single-use enrollment; admin-only worker reads; revocation; SQLite migrations
and transactions; protected credential-file handling; explicit `httpx` trust
settings; a Host allowlist; loopback-only plaintext HTTP; a request body cap;
rate limits; a worker quota; and bounded audit records. Backup/restore response,
server and deployment hardening, and independent security review remain open.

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
- Workers enroll with a single-use token, store a scoped credential and send
  authenticated heartbeats over loopback HTTP or verified HTTPS.
- The Worker Agent runs in the foreground, detects hardware once, enrolls,
  stores its credential and sends heartbeats.
- Resource limits and worker recommendations are **advisory**. Hardware, tags
  and metrics remain self-reported and may be false.
- **There is no task execution, inference, sandbox or file-transfer feature.**
- Authentication, scoped enrollment credentials, revocation, request guards,
  rate limits and audit events exist in the current development branch.
- The Agent saves credentials in a per-user protected file. A compromised local
  account can still use that credential.
- Plain HTTP is restricted to literal loopback peers and Host values; remote
  requests require HTTPS. Certificate provisioning and server deployment remain
  operator responsibilities.
- Request rate limits reset on process restart. Server header limits and
  slow-connection protections are not configured by the application.
- These controls are not a security review or proof of safe untrusted-network
  deployment. Loopback remains the supported development setup.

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

1. **User / browser → Coordinator.** Sensitive endpoints require role-based
   bearer authentication. Host and request guards reject malformed or
   disallowed traffic.
2. **Coordinator → Worker Agent.** Worker bearer credentials authenticate
   heartbeats; the Agent verifies HTTPS for non-loopback URLs. A stolen bearer
   can still be replayed until revoked.
3. **Worker Agent → local OS and subprocesses.** The agent runs with the
   invoking user's privileges and calls `nvidia-smi` via `PATH`.
4. **Worker Agent → future task/inference sandbox.** Does not exist yet. It must
   be an isolation boundary before any task execution is added.
5. **Task submitter → Coordinator → Worker.** Does not exist yet. It will need
   identity, authorization and abuse controls.
6. **Administrator → configuration and secrets.** The offline bootstrap prints
   the admin token once; operators must store it securely and protect TLS keys.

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

These are real current protections. Authentication and transport controls are
listed alongside their limits.

| Protection | Where | Limitation |
|---|---|---|
| Strict request validation | Pydantic models with `extra="forbid"`, bounded fields | Does not prove who sent the request |
| Worker ID format restriction | `WORKER_ID_PATTERN` | Prevents path/log injection, not impersonation |
| Duplicate ID rejection | `409 Conflict` on enrollment | Prevents silent overwrite; admin-issued identity-bound token is required |
| Agent stops on `409` | Worker Agent enrollment | Avoids silently taking over an active worker ID |
| Stable hashed default worker ID | `machine_id.py` | Better privacy than hostname/MAC, but not a secret |
| Read-only hardware detection | `opencompute/hardware` | Self-reported data can still be false |
| Fault-isolated sampling | `ResourceSampler` | Failed reads become `null`; values are unverified |
| Request timeout, typed errors and TLS verification | Agent HTTP client | Certificate trust depends on the configured system trust or CA bundle |
| SQLite store with process lock and security tables | Coordinator | Single-process only; not a tamper-proof audit store |
| Host allowlist and loopback HTTP restriction | Coordinator request guard | Do not replace server TLS, authentication or deployment review |
| Local development API docs | FastAPI configuration | Disabled by default; opt-in is not for deployment |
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
| 1 | **Unauthorized worker enrollment.** An attacker attempts enrollment without a valid token. | Mitigated by single-use token; token theft remains possible | Registry pollution and misleading routing | Admin-issued token, worker-ID binding, quota and limits | Secure token delivery and operator process | **High if token exposure occurs** |
| 2 | **Unauthorized heartbeats.** An attacker tries to alter another worker's state. | Mitigated by scoped worker credential; stolen token can be replayed | False online status and metrics | Per-worker credential and revocation | Replay protection and secure endpoint storage | **High if a token is stolen** |
| 3 | **Worker identity squatting.** An attacker tries to claim a legitimate worker ID. | Mitigated by worker-ID-bound enrollment token | Enrollment denial of service | Deliberate admin issuance, token binding, active credential check | Secure handling of enrollment tokens | **High if admin token is compromised** |
| 4 | **Untrusted Coordinator.** The Agent is pointed at a malicious URL. | Plain HTTP remote URLs rejected; HTTPS certificate verification enabled | Hardware and utilization data disclosed; future task injection | TLS verification, optional CA bundle, no environment proxy trust or redirects | Independent CA/pinning and deployment review | **High** |
| 5 | **Worker data disclosure.** An unauthenticated caller tries to list workers. | Mitigated by admin authorization | Exposure of machine details and usage patterns | Admin-only list, detail and routing operations | Protect the admin credential and endpoint | **High if admin token is stolen** |
| 6 | **Registry exhaustion.** An attacker floods enrollment attempts. | Bounded by request rate limits and 1,000-worker quota | Coordinator resource exhaustion | 1 MiB body cap, per-IP and per-credential sliding windows | Server header/connection limits and load testing | **Medium** |
| 7 | **Malicious future workloads.** A task executes arbitrary code on a worker. | **Future architectural risk** (no tasks yet) | Remote code execution, data theft, lateral movement | Task execution does not exist | Strict task schema, local policy check, sandbox | **Critical before tasks** |
| 8 | **Resource exhaustion.** A task consumes all CPU/RAM/GPU or disk. | **Future architectural risk** (no tasks yet); current limits are advisory | Host freeze, data loss, owner disruption | Live sampling and advisory `accepting_tasks` | Local enforcement, quotas, timeouts, watchdogs | **Critical before tasks** |
| 9 | **Prompt and model-data exposure.** Prompts or outputs leak via logs, storage or another tenant. | **Future architectural risk** (no inference yet) | Privacy breach, IP leakage | None; not collected today | No prompt logging by default, encryption, retention limits, tenant isolation | **High before inference** |
| 10 | **Compromised worker attempts lateral movement.** A worker is used as a pivot. | **Future architectural risk** (no tasks yet) | Access to other machines and data | No task execution currently | Network isolation, least privilege, sandbox, egress control | **Critical before tasks** |
| 11 | **DNS rebinding against localhost.** A malicious web page reaches the local Coordinator. | Reduced by exact Host allowlist and loopback peer checks | Browser-origin API actions | Host allowlist and bearer authorization | Browser-origin/CSRF review | **Medium on localhost** |
| 12 | **Oversized request body.** Large JSON bodies exhaust memory/CPU. | Mitigated by 1 MiB pre-parse cap | Denial of service | Bounded body buffering | Server header and slow-connection limits | **Low to Medium** |
| 13 | **PATH hijack of `nvidia-smi`.** A local attacker replaces the binary. | Current vulnerability | Code execution as the agent user | Fixed argument list, no shell, timeout | Absolute path, least privilege, NVML | **Medium** |
| 14 | **Proxy/CA environment interception.** Environment variables change Agent routing or trust. | Mitigated in the Agent client | Traffic redirection or false trust | `trust_env=False`, redirects disabled, certificate verification enabled | Optional dedicated CA deployment and review | **Medium** |
| 15 | **Dependency compromise.** A pinned package is malicious or vulnerable. | Current vulnerability | Supply-chain compromise | Version pinning; CI `pip-audit` added in Phase 3.4 | SBOM, dependency review process, hash pinning | **High** |
| 16 | **Credential misuse and response gaps.** A stolen token is used before revocation. | Partly mitigated | False heartbeats or unauthorized admin actions | Revocation and bounded audit log | Faster detection, external audit protection and incident runbook | **High** |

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

Current implementation state follows. Details and acceptance conditions are in
the security architecture; the current branch has not had an independent audit:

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
- **Rate and request limits.** A 1 MiB request cap, per-IP/per-credential
  sliding windows and a 1,000-worker limit are implemented. Values still need
  load testing. Server header and slow-connection limits remain unconfigured.
  GPU/VRAM enforcement is platform-dependent, and future task execution must
  refuse work whose limits cannot be enforced.

### Remaining current risks

These are residual risks or mitigated attack paths. OpenCompute is not ready for
untrusted or public network deployment. Malicious local processes and
misconfigured TLS/Host settings remain relevant.

1. **Stolen enrollment or admin token.** A stolen admin token can issue worker
   enrollment tokens and read registry data; a stolen enrollment token can
   enroll its bound worker once.
2. **Stolen worker credential.** A stolen bearer can replay that worker's
   heartbeat until an administrator revokes it.
3. **Weak server deployment.** The app requires HTTPS off loopback, but
   certificate/key provisioning and server hardening are manual.
4. **Request exhaustion outside application caps.** The body is capped at
   1 MiB, but header sizes, connection counts and slow clients need server-level
   limits.
5. **Incomplete backup/restore runbook.** Restoring an old database can restore
   old active credentials unless the operator follows a revocation procedure.

### Current architectural weaknesses

These are not directly exploitable by themselves, but they block safe growth.

- **One admin identity.** The single administrator credential has no named-user
  attribution or fine-grained permissions.
- **Advisory limits only.** The Coordinator records `accepting_tasks`, but
  nothing enforces CPU, RAM, GPU or time limits.
- **Hardware remains self-reported.** Credentials prove which worker token sent
  data, not that its hardware or metrics are truthful.
- **Hardware detection invokes `nvidia-smi` through `PATH`.** A local attacker
  can replace the binary.
- **In-process limits reset on restart.** They are not distributed, but the
  database lock allows only one supported Coordinator process.
- **SQLite audit data is not tamper-proof.** A privileged host user can alter
  the database and audit records.
- **CORS is not enabled.** This gives accidental partial browser protection, but
  it is not a designed security control.

### Consequence: stolen worker credential

A worker credential is a bearer secret; anyone who obtains one can use it until
revocation.

If a worker credential is stolen:

- An attacker can send heartbeats as that worker, keep it online, inject false
  metrics, and flip `accepting_tasks`.
- The attacker can use any worker-scoped endpoint that the credential authorizes.
- The attacker cannot use it to authenticate as a different worker, because the
  implementation binds each credential to one worker ID.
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

Unlike the former unauthenticated API, a caller now needs an active role-specific
credential to register or heartbeat. Stolen bearer credentials remain replayable
until they are revoked.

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

Worker data and credential hashes persist across restart. The Agent stops after
an authenticated `404` or a `401`; an administrator must deliberately recover
the worker. No authenticated self-service recovery flow exists.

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

Rows below distinguish implemented controls from remaining requirements. The
security architecture is still a design reference and test results do not
replace a security review.

| Control | Status | Depends on |
|---|---|---|
| Distinct worker/admin/enrollment token types and dispatcher | Implemented; covered by API tests | Credential primitives |
| Short-lived, single-use, worker-ID-bound enrollment | Implemented; concurrent consumption tested | SQLite and credential primitives |
| Atomic enrollment and re-enrollment | Implemented; uncertain responses require deliberate recovery | SQLite transactions |
| Per-worker opaque credentials, SHA-256 hashing and revocation | Implemented; persisted hashes tested | Enrollment and storage |
| Admin token bootstrap and rotation | Implemented; credential is printed once by offline CLI | Persistent storage |
| Admin-only worker reads in v1 | Implemented; role misuse tested | Admin authentication |
| Generic `401` policy and authenticate-authorize-resolve ordering | Implemented; selected denial paths tested | Authentication dispatcher |
| SQLite worker and security schema, migrations, transactions, process lock and fail-closed startup | Implemented and tested for current paths | Database corruption/restore scenario coverage remains |
| Backup/restore security procedure | Required for v1; not implemented | Persistence |
| Platform-specific credential-file permissions and atomic writes | Implemented and tested on the current Windows host; other OS coverage remains | Agent storage |
| HTTPS verification, SAN/hostname checks, `trust_env=False` and redirects off | Implemented in the Agent client; server certificate provisioning is manual | Worker authentication and configuration |
| Literal-loopback HTTP exception; `http://localhost` rejected | Implemented in Agent URL validation and Coordinator request guard | Configuration validation |
| Audit of failures and state transitions with bounded retention | Implemented for selected security/state events; retention is row-capped | Authentication and storage |
| Breaking migration away from anonymous registration | Implemented in current Coordinator and Agent APIs | Coordinated release and re-enrollment |
| Rate limits, body limits and worker count | Implemented in-process; provisional values need load testing | Authentication and storage |
| Host-header allowlist | Implemented with exact entries and no forwarded-header trust | None |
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
