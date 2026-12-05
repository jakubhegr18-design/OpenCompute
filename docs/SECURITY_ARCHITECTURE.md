# OpenCompute Security Architecture

## Status: security design; security foundation partially implemented

This document is the approved design specification for OpenCompute security.
The current development source implements role-separated credentials, atomic
single-use enrollment, worker credential persistence and revocation, admin-only
worker reads, verified Agent TLS settings, local Coordinator transport guards,
request-size and rate limits, bounded audit events, SQLite persistence and
advisory worker recommendations. This work has not been independently reviewed
and does not establish that deployments are safe for untrusted or public
networks. Task execution and inference remain absent.

Temporary Coordinator outages are handled locally by the Worker Agent: it can
continue hardware sampling, retain a bounded protected metrics buffer, and
retry until the Coordinator returns. This does not provide centralized routing
or a backup Coordinator. Whole-host failover remains a separate future design;
the single-process SQLite Coordinator cannot be replicated by sharing its file
over a network.

Current implementation status:

- **Authentication and enrollment exist, but operational recovery and deployment
  guidance remain incomplete.**
- **TLS configuration is enforced at the Agent and plain HTTP is restricted to
  literal loopback at the Coordinator; certificate provisioning is manual.**
- **Request controls are in-process and provisional; inbound header and slow
  connection limits remain the responsibility of the server or deployment.**
- **No enforced local resource limits.**
- **No task execution, sandbox, or remote command interface.**

Requirements not yet implemented remain design proposals. Section 13 identifies
which controls exist in the current branch; do not infer implementation from a
requirement alone.

### Status labels used in this document

| Label | Meaning |
|---|---|
| **Implemented today** | Exists in the current source and has been verified. |
| **Required for v1** | Approved requirement for the first security release; see section 13 for implementation status. |
| **Planned** | Approved direction for a later phase. Not implemented. |
| **Deferred / optional** | Explicitly outside v1; may be revisited later. Not implemented. |
| **Not supported** | Deliberately excluded or forbidden. |

### Design requirements are not tested behaviour

A statement that something **must** happen is a design requirement, not evidence
that it does happen. This document does not claim that any control has been
tested. The acceptance-test checklist in section 13 is the minimum evidence
needed before a control can be described as implemented.

Use `README.md` and `docs/API.md` for current configuration, command-line and
endpoint names. Examples in this architecture document explain the design and
may not include the full current interface.

---

## 1. Scope, principles and trust boundaries

### 1.1 Principles

1. **The computer owner remains in control.** A Coordinator must never be able
   to override a worker owner's local policy.
2. **Identity and authentication are separate.** A worker ID identifies a
   worker; it does not prove who is calling.
3. **Fail closed.** Missing, invalid, revoked or wrong-role credentials are
   rejected. There is no anonymous fallback and no "disable security to make it
   work" mode.
4. **Role separation.** Worker, admin and enrollment credentials are distinct
   token types. One type must never authorize another type's operations.
5. **No plaintext Coordinator secrets at rest.** The Coordinator stores only
   credential hashes. The Worker Agent necessarily holds a usable credential in
   plaintext-equivalent form so it can authenticate; that local file is the
   asset protected by file permissions, not by hashing.
6. **No secrets in URLs, logs, or ordinary API responses.**
7. **Server time is authoritative.** Token expiry and security timestamps are
   evaluated in Coordinator-side UTC. Client clocks are not trusted.
8. **Defense in depth.** Authentication, TLS, rate limiting, audit logging and
   local policy are separate layers, not substitutes for each other.
9. **No arbitrary remote shell.** Future tasks must be declarative, locally
   validated and sandboxed.
10. **Document limitations honestly.** A design document is not a security
    guarantee.

### 1.2 Trust boundaries

| Boundary | What crosses it | Current state | Proposed protection |
|---|---|---|---|
| **User / browser → Coordinator** | HTTP requests to the API | Role-based credentials, Host allowlist, request cap and in-process rate limits | Keep admin tokens private; deployment/server hardening remains |
| **Coordinator → Worker Agent** | Heartbeats, metrics, future task descriptions | Worker bearer credentials; Agent verifies HTTPS when remote | Protect endpoint credentials; task execution is not implemented |
| **Worker Agent → local OS and subprocesses** | Hardware reads, `nvidia-smi` calls | Runs with the invoking user's privileges; no sandbox because there is no task execution. | Local policy, least privilege, fixed subprocess arguments, future sandbox. |
| **Administrator → configuration and secrets** | Enrollment tokens, admin tokens, TLS keys | Admin token is hash-only in SQLite; Agent token file uses OS-protected permissions | Operator must secure TLS keys and enrollment-token delivery |
| **Future task submitter → Coordinator → Worker** | Prompts, model inputs, outputs, files | Does not exist. | Accounts, authorization, quotas, sandbox, retention controls. |
| **Local unprivileged user / local malware → agent files** | Credential file, logs, configuration | Per-user file permissions and credential revocation | Same-user malware can still use the credential; do not log secrets |

### 1.3 Assets

| Asset | Why it matters |
|---|---|
| Worker hardware | CPU, RAM, GPU, VRAM, disk, network and power belong to the owner. |
| Owner's foreground work and OS | Resource use or compromise could disrupt the machine. |
| Worker credential | Allows heartbeats and, in future, worker-scoped actions. |
| Admin credential | Allows enrollment, inspection, revocation and audit access. |
| Enrollment token | Allows one registration; short-lived and single-use. |
| Registry integrity | False workers or metrics corrupt routing decisions. |
| Coordinator availability | A flooded or crashed Coordinator stops the network. |
| Coordinator database | Contains worker records, credential hashes, enrollment state and audit events. |
| Prompts, model inputs and outputs | Sensitive user data once inference exists. |
| Files and credentials on worker machines | Must never be reachable by tasks. |
| Logs and configuration | May contain identifiers; must not contain secrets. |

---

## 2. Identity, credentials, roles and token model

### 2.1 Worker ID is an identifier, not a secret

**Implemented today:** the Worker Agent generates a default ID of the form
`worker-<12 hex characters>` by taking the first 12 hex characters of a SHA-256
digest over a local machine identifier plus a fixed domain-separation salt. On
Windows it prefers the registry `MachineGuid`; on Linux it prefers
`/etc/machine-id`; otherwise it uses hostname plus `uuid.getnode()`.

**Important nuances:**

- The ID is **not** a credential and must never authenticate a caller.
- It is sent to the Coordinator and appears in URLs, so it may be logged and may
  be visible to an administrator.
- It is **not always stable**. If no machine identifier can be read, the current
  implementation falls back to a random 12-hex ID, which changes across restarts.
  A user-supplied worker ID can also override the default.
- The truncated 48-bit digest is pseudonymous, not anonymous. It does not expose
  the hostname or MAC address as plain text, but it is not a privacy guarantee.

Today, knowing a worker ID is enough to send heartbeats, because there is no
authentication. That is a current vulnerability, not a property to preserve.

### 2.2 Three distinct token types

**Required for v1:** worker, admin and enrollment credentials are separate token
types. They must never be interchangeable.

| Token type | Illustrative prefix | Purpose | Stored by Coordinator | Lifetime |
|---|---|---|---|---|
| **Enrollment token** | `oc_enroll_` | Authorizes one initial registration. | SHA-256 hash only | Approximately 15 minutes; single use. |
| **Worker credential** | `oc_worker_` | Proves the caller is the worker it claims to be. | SHA-256 hash only | No automatic expiry in v1; revoked explicitly. |
| **Admin credential** | `oc_admin_` | Authorizes administrative actions. | SHA-256 hash only | No automatic expiry in v1; rotated or revoked explicitly. |

Prefixes are illustrative, but they **must be distinct and non-overlapping** in
the implementation. Each token type must also have a separate storage record or
an equally strict token-type field. A single lookup table with a nullable
`role` column is not acceptable unless the role check is enforced everywhere.

### 2.3 Binding

A worker credential is bound to exactly one worker ID. The Coordinator must
verify both:

1. The credential exists in the worker-credential store and is not revoked.
2. The credential's `worker_id` matches the worker ID in the request.

A credential for Worker A must never authenticate Worker B. Without the second
check, any authenticated worker could impersonate any other worker.

**Required for v1:** an enrollment token for a real worker is bound to the
expected worker ID. The worker cannot choose a different ID during enrollment or
re-enrollment. Simulated workers may use an unbound token only in an explicit
development mode; that mode must not be available in a production configuration.

### 2.4 One authentication dispatcher

**Required for v1:** one unambiguous authentication dispatcher performs these
steps for every authenticated request:

1. Parse the presented bearer token and determine its claimed type from the
   prefix or an equivalent explicit marker.
2. Reject malformed or unknown-format tokens with a generic `401`.
3. Look up the token **only** in the store for its claimed type. Never fall back
   to another store.
4. Hash the presented token and compare it with the stored hash using the
   indexed lookup; use a constant-time comparison where a direct comparison is
   unavoidable.
5. Check revocation state and, for enrollment tokens, expiry.
6. Check that the token type is allowed for the requested operation.
7. Resolve the requested resource only after steps 1–6 succeed.

A worker credential used on an admin route, an admin credential used on a
heartbeat route, or an enrollment token used as either must receive the same
generic `401` as an invalid credential. The caller must not learn that the token
was valid for a different role.

### 2.5 Bearer replay

A bearer credential is a bearer secret. If it is stolen, it can be replayed until
it is revoked. TLS prevents passive capture on the network, but it does not
prevent replay by someone who already has the token. Request signing with a
timestamp and nonce is **deferred / optional** and is not part of v1.

---

## 3. Enrollment tokens and one-time enrollment

### 3.1 Principle

**Required for v1:** ordinary registration must not be trusted automatically. A
new worker must be explicitly authorized by an administrator.

The current `POST /api/v1/workers` endpoint accepts anonymous registration. In
the proposed architecture it becomes an enrollment operation that requires an
enrollment token.

### 3.2 Enrollment token properties

| Property | Required rule |
|---|---|
| Generation | Cryptographically secure random value, at least 256 bits. |
| Format | A distinct recognizable prefix plus a URL-safe random string. |
| Lifetime | Approximately 15 minutes from Coordinator-side issuance. |
| Use | Single-use. A consumed token cannot enroll a second worker. |
| Binding | Bound to the expected worker ID for real workers. Re-enrollment is allowed only for an existing worker with no active credential. |
| Storage | Only a SHA-256 hash is stored by the Coordinator. |
| Delivery | Out-of-band by the administrator. Never in a URL or public log. |
| Logging | Never logged in plaintext. |
| Time source | Expiry is evaluated using Coordinator-side UTC, not client time. |

A leaked token cannot be reused indefinitely, a replayed enrollment request
fails after the first success, and binding prevents a stolen token from
registering an arbitrary identity.

### 3.3 Enrollment flow

1. The administrator creates an enrollment token for a specific worker ID using
   an administrative command or API. The plaintext token is shown **once**.
2. The administrator delivers the token to the worker owner out-of-band.
3. The owner starts the agent with the enrollment token, preferably from a
   protected file or an interactive prompt. The token must not be passed on the
   command line where process listings or shell history can expose it.
4. The agent calls the registration endpoint with the enrollment token in an
   `Authorization: Bearer ...` header.
5. The Coordinator validates the token, checks that the bound worker ID is either
   unused or belongs to an existing worker with no active credential, creates or
   reactivates the worker, generates a per-worker credential, stores only its
   hash, marks the enrollment token used, and commits atomically. If an active
   credential already exists for that worker ID, the Coordinator returns `409`
   and does not overwrite it.
6. The Coordinator returns the worker record plus the new worker credential
   **once**, with `Cache-Control: no-store`.
7. The agent stores the credential locally with restrictive permissions and
   atomically replaces any previous credential file, then discards the
   enrollment token.

### 3.4 Atomicity and concurrent enrollment

**Required for v1:** token consumption and worker/credential creation or
replacement occur in one database transaction. A read-then-write sequence is not
sufficient.

The implementation must use database constraints and a conditional update, for
example:

```sql
BEGIN IMMEDIATE;
UPDATE enrollment_tokens
   SET used_at = :now, used_by_worker_id = :worker_id
 WHERE token_hash = :hash
   AND used_at IS NULL
   AND expires_at > :now
   AND (expected_worker_id IS NULL OR expected_worker_id = :worker_id);
-- Require rowcount == 1 before proceeding.
-- New worker: insert the worker row.
-- Existing worker with no active credential: keep the worker row and replace
-- the credential; do not insert a duplicate worker.
INSERT INTO workers (...) VALUES (...) ON CONFLICT (worker_id) DO NOTHING;
INSERT INTO worker_credentials (...) VALUES (...);
COMMIT;
```

For re-enrollment, the worker row is retained and a new credential row is
inserted only when the worker has no active credential. A partial unique index
on `worker_credentials(worker_id) WHERE revoked_at IS NULL`, or an equivalent
transactional constraint, must prevent two active credentials for one worker. If
an active credential already exists, the credential insert fails and the whole
transaction rolls back, leaving the enrollment token unused; the Coordinator
returns `409`.

The exact SQL is illustrative. The requirements are:

- A uniqueness constraint or primary key on the token hash.
- A uniqueness constraint on the worker ID.
- A conditional update whose affected-row count is checked.
- A rollback if any step fails.
- No window in which a token is marked used but the worker or credential is
  missing, or vice versa.
- No window in which two active credentials exist for one worker.
- Re-enrollment must not change the worker ID or create a duplicate worker row.

Two concurrent requests with the same token must result in exactly one success.
The loser receives a generic `401`, not a partially created worker.

### 3.5 Recovery when the enrollment response is lost

The Coordinator may commit enrollment and then lose the response carrying the
new credential (network drop, agent crash, proxy timeout). The token is now
consumed, the worker record exists, and the agent does not hold the credential.

**Required recovery:** the administrator revokes the orphaned worker credential
and issues a new enrollment token bound to the same worker ID. Because the worker
record now has no active credential, the re-enrollment path in section 3.3
atomically replaces the credential without creating a duplicate worker. The agent
must not silently re-enroll, and the Coordinator must not expose an anonymous
"recreate my credential" endpoint.

The same path applies to a worker persisted before credentials existed (for
example, Phase 2B.1 data) and to a restored worker after the restore policy
revokes its credential.

The agent must report the failed enrollment clearly and exit with a non-zero
status. It must not delete or overwrite an existing credential file until a new
enrollment has succeeded.

### 3.6 Register-only / `--once` mode

**Decision for v1:** `--once` is supported, but it is an enrollment-and-persist
operation, not a credential-less registration.

- It must obtain the worker credential and persist it atomically before exiting.
- If credential persistence fails, it must exit non-zero and report that the
  enrollment token may have been consumed and that administrator recovery may be
  required.
- It must not print the credential to standard output, logs or shell history.
- A later normal agent run uses the persisted credential and does not require a
  new enrollment token.

### 3.7 No automatic anonymous re-enrollment

**Required for v1:** if an agent loses its credential, or the Coordinator no
longer recognizes it, the agent must stop and tell the owner to obtain a new
enrollment token. The administrator can then use the re-enrollment path in
section 3.3. The agent must **not** silently re-register.

This is a deliberate change from today's behaviour, where a heartbeat `404`
causes the agent to re-register automatically. Automatic re-enrollment would
defeat the purpose of authentication.

---

## 4. Per-worker opaque bearer credentials

### 4.1 Format

**Required for v1:** each worker receives a long random opaque token:

```text
<worker-prefix>_<base64url-encoded 32 random bytes>
```

Properties:

- At least 256 bits of entropy.
- Generated with a cryptographically secure random source.
- Unique per worker.
- Independently revocable.
- Never derived from the worker ID, hostname, MAC address, or hardware.

### 4.2 Transport

The credential is sent in the standard HTTP header:

```http
Authorization: Bearer <worker-credential>
```

Rules:

- Never accept credentials in the query string or URL path.
- Never put credentials in the `Location` header.
- Never return credentials from listing or detail endpoints.
- Never write credentials to application logs, audit logs, error messages or
  exception tracebacks.
- Use `Cache-Control: no-store` on any response that contains a new credential.
- Do not log or capture response bodies that contain credentials in proxies,
  APM tools or debug middleware.

### 4.3 Generation and hashing at rest

Use the operating system's cryptographically secure random source, such as
Python's `secrets` module. Do not use `random`, timestamps, hostnames, or
predictable counters.

The Coordinator stores only a SHA-256 hash of each credential. The plaintext
token is shown once and is never stored. SHA-256 is appropriate here because the
token has 256 bits of entropy and brute-forcing it is infeasible. SHA-256 is
**not** appropriate for human-chosen passwords; if human passwords are ever
introduced, use a slow password-hashing function such as Argon2id for those
separate credentials.

Where a direct comparison is needed, use a constant-time comparison function.
Database lookup by hash is the primary mechanism; do not compare plaintext
tokens in application code.

### 4.4 No automatic expiry in v1

**Decision for v1:** worker credentials do not expire automatically. The initial
lifecycle is explicit revocation plus deliberate re-enrollment. Do not implement
an "is not expired" check for worker credentials in v1.

Automatic expiry, renewal and scheduled rotation are **planned** but not part of
v1.

### 4.5 What hashing does not protect

- It does not protect the agent's local credential file. If the file is stolen,
  the attacker has the plaintext credential.
- It does not protect a compromised Coordinator process that can observe tokens
  before hashing.
- It does not prevent replay of a stolen bearer token.
- It does not make a weak token strong. Entropy is the foundation.
- It does not prevent a privileged machine owner from rewriting the database.

A server-side pepper (HMAC key) is **deferred / optional**; it adds
key-management work and is not required for v1.

### 4.6 Credential storage on the Agent

**Required for v1:** the agent stores the worker credential locally with
platform-appropriate protection. The exact path is a proposed implementation
detail, but the protections are requirements.

| Platform | Required protection |
|---|---|
| Windows | A file whose ACL grants access only to the current user (and the agent service account, if different). Use Windows ACL APIs or `icacls`-equivalent tooling. `os.chmod` alone does **not** establish secure Windows ACLs. |
| Linux | A directory normally mode `0700` and a file normally mode `0600`, owned by the account running the agent. |
| macOS | A directory and file with restrictive POSIX permissions (`0700` / `0600`), or a platform secret store when one is added later. |

Additional requirements:

- Use an atomic write: create a temporary file in the same directory with
  restrictive permissions, write the credential, flush and fsync, then atomically
  replace the destination.
- Avoid following symlinks where practical; reject a credential path that is a
  symlink or is not owned by the expected account.
- Do not expose credentials in command-line arguments, logs, exception messages,
  crash dumps, or ordinary environment variables.
- Do not include the credential in backups or roaming profiles unless the backup
  itself is protected. Roaming profiles can copy secrets to a server.
- If the credential file is missing, unreadable or malformed, stop and require
  deliberate re-enrollment. Do not generate a replacement credential silently.
- OS keyring, Windows DPAPI and equivalent platform secret stores are
  **deferred / optional**. Until then, file permissions are the protection.

### 4.7 Revocation and rotation

**Revocation is required for v1.** Revoking a worker:

1. Marks its credential revoked in persistent storage.
2. Rejects the next authenticated request with `401`.
3. Causes the agent to stop and report that administrative recovery is needed.
4. Marks the worker unavailable and records an audit event.

Revocation must be immediate. Do not add a long-lived credential cache that
would delay it.

The worker record is retained after revocation. A later re-enrollment with a
token bound to the same worker ID replaces the revoked credential atomically;
this is the recovery path for a lost enrollment response and for post-restore
re-enrollment. Re-enrollment must not create a second worker row or a second
active credential.

**Worker credential rotation is planned, not part of v1.** The initial lifecycle
is revocation plus deliberate re-enrollment. Do not describe worker rotation as
an available feature.

**Admin credential rotation is required for the admin lifecycle.** See section 5.

---

## 5. Admin authentication and authorization

### 5.1 One opaque admin token in v1

**Required for v1:** administrative actions require a distinct admin bearer
token with at least 256 bits of randomness. The Coordinator stores only its
SHA-256 hash. The admin token must never be stored in plaintext in the database.

The token has a distinct prefix and a separate storage record. It is sent as
`Authorization: Bearer ...`, but the authentication dispatcher must treat it as
an admin credential and must reject it for worker heartbeat operations.

### 5.2 Bootstrap

**Implemented:** run `python -m opencompute.coordinator.security_cli
bootstrap-admin` while the Coordinator is stopped. It creates the database if
needed and prints the first admin credential once.

- There must be no default admin password and no built-in credential in source.
- The command must refuse to overwrite an existing active admin credential
  without an explicit, separate recovery action.
- The plaintext token must not be written to a log or a normal application data
  file.

### 5.3 Admin storage

The administrator stores the plaintext admin token in a password manager or a
protected file with restrictive permissions. It must not be committed to the
repository, placed in a project configuration file, or pasted into a public
issue. The Coordinator stores only the hash.

### 5.4 Offline recovery

**Required for v1:** if the admin token is lost, recovery requires local access
to the Coordinator host and an explicit administrative recovery command. The
command must:

1. Require explicit confirmation.
2. Revoke the old admin credential.
3. Generate a new admin credential and print it once.
4. Record an audit event.
5. Never enable an unauthenticated or default-credential mode.

An online "reset admin token without authentication" endpoint is **not
supported**.

### 5.5 Admin rotation

**Required for v1:** an administrator can rotate the admin token. A safe
routine rotation issues a new token, delivers it through a protected channel, and
revokes the old token after the new one is in use. A short overlap is permitted
only if operationally necessary and must be bounded and audited.

**Suspected compromise is different.** If the admin token is suspected stolen or
exposed, revoke it immediately. Do not keep the old token valid during an
overlap. Generate a new token, deliver it through a protected channel, and record
an audit event. The same immediate-revocation rule applies if a token may have
appeared in a log, a committed file, or an untrusted conversation.

### 5.6 Authorization rules

| Role | Permissions |
|---|---|
| **Worker credential** | Send its own heartbeat only. It does **not** enroll, read worker listings or read its own record in v1. |
| **Enrollment token** | Enroll the bound worker once. It does **not** send heartbeats or call admin endpoints. |
| **Admin** | Create enrollment tokens; list/read workers; revoke worker credentials; rotate the admin token; view audit events; perform recovery. |
| **Unauthenticated** | Health check only. |

- Worker tokens must not access admin endpoints.
- Admin tokens must not be accepted as worker heartbeats.
- Enrollment tokens must not authenticate as either workers or admins.
- **Worker reads are admin-only in v1.** The agent does not need a read endpoint;
  its registration and heartbeat responses are sufficient.
- There is no public worker-listing mode and no configuration switch to make
  worker reads public.
- Unknown worker IDs return `404` to an authenticated admin. That is a resource
  lookup result, not a credential oracle.

### 5.7 Named multi-admin identities are deferred

**Deferred / optional:** named multi-admin identities, individual
administrator attribution, per-admin permissions and single sign-on. V1 has one
admin token. Audit events therefore identify the admin role, not a named person.
This limitation must be documented in operational guidance.

### 5.8 API documentation endpoints

**Required for v1:** `/docs`, `/redoc` and `/openapi.json` are disabled or
admin-protected outside an explicit development configuration.

- Development means a deliberate local configuration, not merely "the service
  happens to be listening on localhost."
- The production default is disabled.
- Admin-protecting the documentation is acceptable, but disabling it is simpler
  and preferred for v1.

### 5.9 Health endpoint

**Required for v1:** `/health` may remain public so a process supervisor can
check liveness. It returns only a minimal static status such as
`{"status": "ok"}`.

- It must not expose version, hostname, worker counts, database paths,
  configuration, uptime or credential state.
- It should not perform expensive database work. Any deeper readiness check is
  admin-only.
- Rate limiting for the health endpoint is planned with the rest of the request
  limits.

### 5.10 No plaintext admin secret at rest on the Coordinator

The Coordinator database contains only the admin credential hash. A stolen
database does not directly reveal the admin token, but it may reveal metadata
and audit events. Hashing does not protect a compromised Coordinator process that
observes the token before hashing.

---

## 6. Authentication, authorization, HTTP status and agent recovery

### 6.1 Processing order

**Required for v1:** every authenticated request follows this order:

1. **Authenticate** the presented credential.
2. **Check role and authorization** for the requested operation.
3. **Resolve the requested resource.**

Resource lookup must never happen before authentication. This prevents worker-ID
enumeration and avoids leaking whether a worker exists to an unauthenticated
caller.

### 6.2 Public HTTP status policy

| Situation | Public response | Notes |
|---|---|---|
| Missing credential | `401` | Generic message; do not reveal whether a worker or token exists. |
| Invalid or malformed credential | `401` | Same generic message. |
| Revoked credential | `401` | Same generic message; log the reason internally. |
| Wrong-role credential | `401` | A worker token on an admin route, an admin token on a heartbeat, or an enrollment token used as either. |
| Expired enrollment token | `401` | Agent stops; do not retry indefinitely. |
| Authenticated worker whose worker record is missing | `404` | Data-integrity incident; see section 6.4. |
| Worker ID already has an active credential | `409` | Enrollment does not overwrite an active credential. Re-enrollment is allowed only when the worker has no active credential. |
| Invalid request body | `422` | Validation error; do not echo secrets. |
| Rate limited | `429` | Include `Retry-After`; do not leak sensitive state. |
| Body too large | `413` | Reject before parsing the full payload. |
| Disallowed Host header | `400` or `421` | Depends on the final middleware choice. |

**V1 does not use `403` for credential or role failures.** A wrong-role token is
a credential failure and receives `401`. `403` is reserved for a future
authenticated-but-not-authorized decision, such as a named admin lacking a
specific permission. It must not be used to reveal that a token was valid for a
different role.

### 6.3 Error-content rules

- Do not distinguish "unknown credential", "invalid credential", "revoked
  credential" and "wrong-role credential" to the caller. All are `401` with the
  same message.
- Do not include the credential, its hash, a credential prefix, or the
  enrollment token in any response.
- Do not include stack traces, database errors, file paths or configuration in
  public responses.
- Log a specific internal reason with a request ID, but redact secrets.
- Do not retry permanently rejected requests in a tight loop.
- **Planned:** rate-limit repeated authentication failures.
- Record authentication failures and security-relevant state changes in the
  audit log.

### 6.4 Database loss versus heartbeat `404`

These are different events:

- **Unknown, invalid, revoked or expired credential:** the Coordinator cannot
  authenticate the caller. Return `401`. This is the normal result after a
  database loss that removed the credential.
- **Credential valid but the authenticated worker's record is missing:** the
  Coordinator authenticated the caller but cannot find the worker row. Return
  `404` and treat this as a **data-integrity incident**, not a normal
  re-enrollment signal.
- **Admin requests an unknown worker ID:** after admin authentication, return
  `404`. This is ordinary resource lookup and does not imply identity loss.

An authenticated `404` does not authorize automatic re-enrollment. The agent
stops and the administrator investigates. A `401` after database loss likewise
requires deliberate re-enrollment. In both cases the administrator uses the
re-enrollment path in section 3.3, which replaces the credential for the existing
worker record without creating a duplicate worker.

### 6.5 Internal error codes

Public HTTP responses stay generic. Internally, the Coordinator should record a
structured reason such as `credential_missing`, `credential_invalid`,
`credential_revoked`, `wrong_role`, `enrollment_expired` or `worker_record_missing`
in logs and audit events. Internal codes must not be returned to the caller in a
way that reveals token validity.

### 6.6 Agent recovery behaviour

**Required for v1:**

| Condition | Agent behaviour |
|---|---|
| `401` | Stop. Report that administrative recovery or re-enrollment is needed. Do not delete the existing credential file automatically. Never re-enroll anonymously. |
| `404` after successful authentication | Stop. Report a data-integrity or identity-loss condition. Do not re-enroll automatically. Do not delete the credential automatically. |
| `409` during enrollment | Stop. Report that the worker already has an active credential. Do not take over another worker's ID. |
| `429` | Respect `Retry-After`; otherwise use bounded exponential backoff with jitter. Do not bypass the limit. |
| `5xx` and network errors | Retry with bounded exponential backoff and jitter, up to a configured cap, then stop and report. |
| `400`, `413`, `422` | Stop and report a configuration or payload problem. Do not loop. |
| Successful enrollment | Persist the credential before sending the first heartbeat. |

A credential is never discarded merely because the Coordinator was unreachable
or returned a transient error. It is discarded only after a successful
re-enrollment replaces it.

---

## 7. SQLite persistence

### 7.1 Current state

**Implemented:** worker records, metrics, credential hashes, enrollment tokens,
admin hashes and bounded audit events persist in SQLite. Migrations are
versioned, writes are transactional, foreign keys are enabled on every
connection, the database uses WAL, and one Coordinator process owns a database
through an OS lock. A restart marks persisted online workers offline; the next
authenticated heartbeat brings a worker online again.

### 7.2 Proposed schema

Use SQLite through Python's standard-library `sqlite3`. This requires no new
runtime dependency.

| Table | Purpose and required constraints |
|---|---|
| `schema_migrations` | Applied schema version. Primary key on version. |
| `workers` | Worker registration data, status, timestamps and latest metrics. `worker_id` unique; Phase 2B.1 also stores a persistent `insertion_order` key. |
| `worker_credentials` | SHA-256 hashes of worker credentials, bound to worker IDs. Primary key or unique constraint on `credential_hash`; foreign key to `workers`; `created_at`, `revoked_at`; index on `worker_id`; a partial unique index on `worker_id` where `revoked_at IS NULL` ensures at most one active credential per worker. |
| `enrollment_tokens` | Hashes of short-lived, single-use enrollment tokens. Primary key or unique constraint on `token_hash`; optional `expected_worker_id`; `created_at`, `expires_at`, `used_at`, `used_by_worker_id`. |
| `admin_credentials` | SHA-256 hashes of admin tokens. Primary key or unique constraint on `credential_hash`; `created_at`, `revoked_at`. |
| `audit_log` | Append-oriented security events with no raw secrets. Integer primary key; timestamp, event type, worker ID, remote address, request ID, internal reason. |

Schema requirements:

- Enable foreign keys (`PRAGMA foreign_keys = ON`).
- Use uniqueness constraints rather than relying on application checks alone.
- Use `CHECK` constraints for bounded lengths and valid states where practical.
- Keep credential hashes in dedicated tables or a rigorously enforced token-type
  column; do not mix token types in one ambiguous store.
- Schema versioning and migrations are required from the first version.

### 7.3 Transactions and concurrency model

The supported deployment is **one Coordinator process**. The current SQLite
worker store holds a cross-process OS lock, so a second cooperating Coordinator
fails startup. SQLite plus future in-process rate limiting is not designed for
multiple Coordinator processes, and high availability is deferred / optional.

**Required for v1:**

- Use WAL mode for normal operation, with a documented understanding that WAL
  improves concurrency but is not itself a security control.
- Use a connection per thread or a serialized connection guarded by a lock;
  do not share a single `sqlite3` connection across threads without protection.
- Set a bounded `busy_timeout` so lock contention fails predictably rather than
  hanging forever.
- Use `BEGIN IMMEDIATE` for security-sensitive write transactions such as
  enrollment, revocation and admin rotation.
- Keep enrollment token consumption and worker/credential creation or replacement
  in one transaction.
- Keep credential revocation and its audit event in one transaction where
  practical.
- Do not hold a write transaction open across network calls or response
  serialization.

These choices reduce race conditions; they do not make SQLite a substitute for
authorization.

### 7.4 Startup, corruption and migration failure

**Required for v1:**

1. Acquire the database process lock, open the database and enable foreign keys.
2. Run a bounded integrity check.
3. Apply pending migrations in a transaction.
4. Load persisted workers.
5. Mark previously online workers offline. Keep them offline until an
   authenticated heartbeat arrives.
6. Keep unexpired, unused enrollment tokens valid.
7. Start the offline monitor.

Failure behaviour:

- **Integrity check fails:** refuse to serve. Do not silently recreate the
  database or discard data. Report that operator recovery is required.
- **Migration fails:** roll back and refuse to serve. Keep the old database
  intact. Do not run partially migrated code.
- **Database cannot be opened:** fail closed. Do not start an in-memory fallback
  with authentication disabled.
- **Back up the database before applying migrations** so a failed migration can
  be investigated.

A worker becomes online on its next heartbeat. Authentication is a later phase.

### 7.5 Database directory and sidecar protection

**Implemented today (Phase 2B.1):** use restrictive directory and file
permissions on POSIX. On Windows, apply and verify ACLs using inbox system
tools. The protected data directory and SQLite files grant access to the
Coordinator account only. The Coordinator rejects a configured directory that
contains unrelated files rather than changing a general-purpose folder's ACL.
Administrators can still take ownership or otherwise access local data. A
failure to apply or verify the ACL prevents startup. Exclude the database from
version control and protect backups. Do not assume that protecting only the
main `.db` file protects WAL contents.

### 7.6 Timestamps

All security-relevant timestamps (enrollment issuance and expiry, credential
creation and revocation, heartbeat last-seen, audit events) are generated and
compared in Coordinator-side UTC. Client-supplied timestamps are not
authoritative for token expiry. A Coordinator clock that is badly wrong can
expire tokens early or late; operational guidance should require reasonable time
synchronization.

### 7.7 Backup and restore are security events

**Required for v1:** restoring an old database backup is treated as a security
event, because an old backup can resurrect credentials or enrollment tokens that
were later revoked or consumed.

Initial restore policy:

1. Stop the Coordinator.
2. Restore the database using a consistent mechanism.
3. Revoke **all** worker credentials.
4. Revoke **all** unused enrollment tokens.
5. Rotate the admin credential.
6. Require every worker to be deliberately re-enrolled. Existing worker records
   are retained; re-enrollment replaces the revoked credential through the path
   in section 3.3 and does not create duplicate workers.
7. Record the restore and the revocations in the audit log.

An old backup must not silently re-enable a revoked credential or a previously
consumed enrollment token. If a monotonic deployment epoch is added later it may
reduce manual steps, but it is not required for v1.

Backup guidance:

- Prefer SQLite's supported backup API or `VACUUM INTO` over copying a live
  database file alone.
- Account for WAL consistency; a copied `.db` without the matching WAL state can
  be stale or inconsistent.
- Protect backups with the same care as the live database.
- Test restore procedures before relying on them.

---

## 8. TLS and HTTP

### 8.1 Why TLS is required

Authentication does not replace encryption. A bearer credential sent over plain
HTTP can be read by anyone on the path. TLS provides confidentiality, integrity
and server identity verification.

### 8.2 URL policy

| URL | Rule |
|---|---|
| `http://127.0.0.1:...` | Permitted only for local development. |
| `http://[::1]:...` | Permitted only for local development. |
| `http://localhost:...` | Rejected for plain HTTP. Use a literal loopback address. HTTPS may use a hostname with certificate/SAN verification. |
| `http://<LAN IP or hostname>` | Rejected at configuration time. |
| `https://...` | Allowed with certificate verification. |
| Any URL with verification disabled | Forbidden. |

Plain HTTP is permitted only for **literal loopback addresses**
(`127.0.0.1` and `::1`). A hostname such as `localhost` can resolve elsewhere
through a modified hosts file or DNS; do not treat the name alone as a security
boundary. Reject `http://localhost` for plain HTTP rather than resolving it,
because resolution reintroduces hosts-file and DNS-rebinding risk. The loopback
exception exists to keep local development and tests usable. It is not a security
boundary and must not be used to justify LAN deployment.

There must be no global "disable TLS verification" switch.

### 8.3 Trust model and certificate identity

**Recommended for a home LAN:** a private certificate authority.

1. Generate a private CA and a Coordinator server certificate with the correct
   DNS and IP subject alternative names.
2. Protect the CA private key with restrictive permissions; keep it offline or
   on the Coordinator host, and never commit it.
3. Put only the CA certificate on each worker PC.
4. Configure the agent to trust only that CA.

**Hostname and SAN verification are mandatory.** The agent must verify that the
certificate matches the hostname or IP address it used to connect. Connecting by
IP requires a matching IP SAN; connecting by DNS name requires a matching DNS
SAN. Disabling hostname verification is not supported.

**Alternative for a single worker:** trust the Coordinator's self-signed
certificate file directly. This is simpler but requires updating the agent when
the certificate changes.

**Public CA:** appropriate only with a real DNS name and internet access. It is
not the default for a home LAN.

Certificate lifecycle requirements:

- Monitor expiry and renew before it lapses.
- Distribute renewed certificates without disabling verification.
- Document what happens when the Coordinator certificate changes.
- If the private CA key is compromised, treat all agent trust as compromised:
  replace the CA, redistribute the new CA certificate, reissue the server
  certificate and audit the event.
- If the CA key is lost, generate a new CA and redistribute it; agents cannot
  verify the old chain.
- CRL/OCSP-based revocation for the private CA is **deferred / optional** for
  v1; short certificate lifetimes and prompt replacement are the fallback.

### 8.4 HTTP client rules

**Required for v1:** the agent's HTTP client must be configured explicitly:

- `httpx` environment trust disabled: `trust_env=False`. Do not let
  `HTTP_PROXY`, `HTTPS_PROXY`, `ALL_PROXY`, `NO_PROXY`, `SSL_CERT_FILE` or
  `SSL_CERT_DIR` silently change routing or trust.
- Explicit certificate trust: pass a dedicated CA bundle or `SSLContext` with
  `verify=...`. Do not rely on the entire system trust store where practical.
- Redirects disabled for authenticated API requests (`follow_redirects=False`).
- Connection and read timeouts enforced.
- No `verify=False` code path exists.
- No "insecure mode" flag.

### 8.5 Server rules

- Run the Coordinator with TLS directly, or behind a reverse proxy that
  terminates client TLS.
- The proxy-to-Coordinator hop must also be protected: use TLS or an
  OS-protected local IPC mechanism such as a Unix domain socket. Do not send
  plaintext HTTP to a loopback backend in a production configuration.
- Do not expose a plaintext backend to the LAN.
- Do not trust `Forwarded` or `X-Forwarded-*` headers unless the proxy is
  explicitly configured and its address is allowlisted.
- Ensure proxy and server access logs do not record `Authorization` headers or
  response bodies containing credentials.
- Use a supported TLS version and avoid deprecated protocol versions.

### 8.6 What TLS does not protect

- A compromised worker or Coordinator endpoint.
- A stolen bearer token.
- A malicious local process with access to the credential file.
- Authorization mistakes.
- Application vulnerabilities.
- Traffic after TLS termination at a compromised proxy.
- A privileged machine owner who can read process memory or rewrite the
  database.

### 8.7 Mutual TLS is deferred

mTLS adds client certificates for workers. It is useful defense in depth but adds
certificate distribution, renewal and revocation complexity. It is **deferred /
optional** and is not supported in v1.

### 8.8 Localhost risks that remain

- A malicious local process can reach the API.
- A malicious web page may attempt DNS rebinding against a localhost service.
- A local user may be able to read files owned by the same account.

Mitigations include authentication on every sensitive endpoint, a Host-header
allowlist, restrictive credential file permissions, in-process rate limits and
a pre-parse request body cap. CORS not being enabled is not a sufficient
control and must not be treated as one. Header and slow-connection limits remain
deployment responsibilities.

---

## 9. Local ownership and resource policy

### 9.1 Owner control requirements

The proposed architecture must satisfy:

1. The Coordinator cannot override locally configured resource policy.
2. The Worker Agent can reject requests that are not authorized locally.
3. Each worker can be disconnected or revoked.
4. Remote requests cannot execute arbitrary shell commands.
5. Future tasks are validated locally before execution.
6. Missing or invalid local policy fails closed before task execution.

### 9.2 Current state

**Implemented today:** the agent declares CPU, RAM, GPU and VRAM thresholds. The
Coordinator computes `accepting_tasks` from the latest sample. These limits are
**advisory**: they do not reserve capacity, throttle, or kill work.

**Phase 5 implemented today:** the Coordinator can return a read-only
recommendation based on online state, `accepting_tasks`, reported hardware,
fresh utilization measurements and worker supplied tags. Worker identity,
hardware and metrics remain unauthenticated and unverified, so the result is
advisory. This does not assign tasks, reserve capacity, or contact a Worker
Agent. There is no task execution today, so there is no remote command surface.

### 9.3 Local policy

**Required before task execution:** the agent reads a local policy that the
Coordinator cannot change. It may include:

- Whether the worker is enabled.
- CPU, RAM, GPU and VRAM thresholds.
- Allowed task types.
- Maximum task duration.
- Whether tasks may use the network.
- Disk and output limits.
- Time windows in which the worker may accept work.

The policy file must be readable only by the agent account. If it is missing,
unparseable or invalid, the agent must fail closed for task execution rather than
falling back to permissive defaults. The Coordinator cannot verify local policy
contents; it must rely on agent enforcement. The agent may report a policy hash
for operational visibility, but the hash is not proof of enforcement.

### 9.4 Pause, stop and revocation

- The local owner can stop the agent with `Ctrl+C`, a service stop, or a future
  local control command.
- A paused agent stops heartbeats, so the Coordinator eventually marks it
  offline.
- **Local owner stop/pause is not the same as server-side revocation.** The owner
  can stop the local process without any Coordinator involvement. Revoking the
  credential in the Coordinator requires administrator authorization.
- A future local control socket must be authenticated and permission-restricted;
  it is a new attack surface, not a free convenience.

### 9.5 No arbitrary remote shell

**Not supported, now or in the proposed first implementation:** a Coordinator
must never be able to send a free-form shell command, script, file path, or
executable name to a worker.

Future work must use a declarative task schema, local validation, and a sandbox.

### 9.6 Resource enforcement is platform-dependent

Local resource enforcement, especially GPU memory enforcement, is
platform-dependent. Some GPUs and drivers do not provide reliable per-process
VRAM limits; MIG or vendor-specific mechanisms may be required. The architecture
must not promise GPU isolation that the hardware cannot enforce.

**Required before task execution:** if a requested resource limit cannot be
enforced locally, the agent must refuse the task rather than pretend the limit is
enforced. Reporting a limit is not the same as enforcing it.

---

## 10. Rate limits, request limits and audit logging

### 10.1 Status

The development branch implements a 1 MiB request body limit, bounded
single-process sliding-window rate limits, a 1,000-worker cap, exact Host
allowlisting, loopback-only plaintext HTTP, and audit records for rate-limit
triggers and rejected Host/transport requests. Values remain provisional and
are not production commitments. Header-size limits and slow-connection
protection must be configured at the HTTP server or deployment layer.

### 10.2 Request limits

Implemented in the application: a 1 MiB body limit before parsing, a 1,000
worker cap, and bounded request fields through Pydantic. The HTTP server or
deployment must still provide bounded header sizes, inbound timeouts and
slow-connection protection. Those deployment controls have not yet been
validated for a supported network setup.

### 10.3 Rate limits

The current application includes:

- Per-IP limits for unauthenticated enrollment and authentication-failure
  traffic.
- Per-credential limits for authenticated traffic.
- Separate limits for enrollment, heartbeat and administrative endpoints.
- `429` responses with `Retry-After`.
- Forwarded client-address headers are ignored; limits use the direct peer
  address. Reverse-proxy deployments are not supported until trusted-proxy
  configuration is implemented and reviewed.
- A maximum registered-worker count to bound registry growth.

In-process sliding windows are used for the intended single-process Coordinator.
They reset on restart and are not shared across processes. A shared store such as
Redis is **deferred / optional** and only relevant if multiple Coordinator
processes are ever supported.

#### Provisional defaults requiring testing

| Control | Provisional default | Notes |
|---|---|---|
| Request body size | 1 MiB | Must be tuned to the largest legitimate payload. |
| Enrollment attempts | 5 per minute per IP; 20 per hour per IP | Protect token guessing and registration floods. |
| Authentication failures | 10 per minute per IP; 100 per hour per IP | Separate from successful heartbeat traffic. |
| Admin requests | 60 per minute per admin token | Tune to operational use. |
| Worker requests, including heartbeats | 60 per minute per worker credential | Increase only after load testing and with bounded worker counts. |
| Maximum workers | 1,000 | Depends on hardware and SQLite write load. |
| Audit retention | 90 days or 100 MB, whichever comes first | Must be bounded and documented. |

These values are provisional and must be validated against real heartbeat load,
SQLite write performance and expected network size.

### 10.4 Host-header allowlist

The Coordinator checks `Host` against `OPENCOMPUTE_ALLOWED_HOSTS`, defaulting to
`127.0.0.1` and `::1`. It does not trust forwarded headers. Plain HTTP is
accepted only when both the peer address and Host are literal loopback IPs;
`localhost` is not accepted for HTTP. HTTPS requests may use a configured
canonical host. A `Host` header is not authentication; the allowlist helps
against DNS rebinding and misconfiguration, but is not a network boundary.

### 10.5 Audit events

**Required for v1:** log authentication failures and security-relevant state
transitions. Do **not** write a full audit event for every successful heartbeat.

Events to log:

- Enrollment token created, used, expired or rejected.
- Worker enrolled.
- Authentication failed, with an internal reason code.
- Credential revoked.
- Admin token rotated or recovered.
- Worker went offline or came back online (state transition, not every
  heartbeat).
- Rate limit triggered.
- Host header rejected.
- Database restore and post-restore revocations.
- Public API documentation access, if admin-protected.

Each event may include:

- Coordinator-side UTC timestamp.
- Event type.
- Worker ID, if known.
- Remote address.
- Request ID.
- A short internal reason code.

Each event must **not** include:

- Raw credentials.
- Credential hashes.
- Enrollment tokens.
- `Authorization` headers.
- Request bodies containing secrets.
- Credential file contents.
- Prompts, model inputs, or outputs.
- Sensitive configuration values.

### 10.6 Redaction and retention

- Apply a logging filter that redacts `Authorization` and token-shaped strings.
- Prefer never constructing log messages that contain secrets over relying only
  on regex redaction.
- Do not log request bodies by default.
- Set a bounded retention period and document it.
- Protect audit files and database files with restrictive permissions.
- Rotate or prune logs to avoid unbounded growth.
- Treat audit storage as a potential denial-of-service target: a flood of
  authentication failures must not fill the disk.

### 10.7 Audit integrity limitations

SQLite "append-only" conventions, an `audit_log` table and hash chains do not
prevent a privileged machine owner or a compromised Coordinator process from
rewriting the database. They only make casual tampering easier to detect.

External tamper-evident audit storage is **deferred / optional**. Until it
exists, audit integrity depends on host security, file permissions and backups.
Do not describe SQLite audit logging as tamper-proof.

### 10.8 What rate limiting cannot do

- It cannot stop a distributed attack with many source addresses.
- It cannot compensate for a stolen valid credential.
- It cannot replace authentication, authorization, or resource enforcement.
- It cannot guarantee availability.

---

## 11. Future task execution security requirements

### 11.1 Status

**Not implemented, now or in this phase.** Task execution, inference, file
transfer, and remote commands do not exist.

The current absence of task execution is the project's strongest safety property
and must not be weakened before the controls below exist.

### 11.2 Requirements before any task execution

1. **Declarative task schema.** No free-form shell command, script, executable
   path, or arbitrary file path.
2. **Allowlisted task types.** Unknown task types are rejected.
3. **Local validation.** The agent checks every task against the owner's policy
   before doing anything.
4. **Authorization.** The Coordinator assigns only tasks the submitter is
   authorized to request and the worker is allowed to accept.
5. **Sandboxing.** Run work as an unprivileged user, in an isolated working
   directory, with a read-only filesystem by default, no host network by
   default, and no access to unrelated files.
6. **Resource enforcement.** CPU, RAM, GPU, VRAM, disk, and time limits must be
   enforced locally, not merely reported. If enforcement is unavailable, refuse
   the task.
7. **Timeouts and process-tree termination.** A task must not outlive its limit.
8. **Output limits.** Bound stdout, stderr, artifacts, and response sizes.
9. **No secrets in task data.** Do not pass credentials or unrelated local files
   into the sandbox.
10. **Audit and kill switch.** The owner must be able to see what is running and
    stop it immediately.
11. **Pull-based delivery.** Prefer the agent pulling tasks over the Coordinator
    connecting inbound to the worker.
12. **Privacy controls.** Do not log prompts or outputs by default; define
    retention and deletion.
13. **Artifact and model provenance.** Do not fetch arbitrary model or artifact
    URLs supplied by a task; validate source, integrity and size.
14. **Network egress controls.** Prevent SSRF and unexpected outbound access by
    default.

### 11.3 Explicitly forbidden

- A Coordinator-controlled shell.
- A Coordinator-controlled arbitrary executable.
- Unbounded task duration.
- Unbounded output or disk use.
- Tasks that can read the worker's credential file.
- Tasks that can reach the host network by default.
- Tasks that can modify the host filesystem outside their sandbox.
- Running tasks as an administrator or root by default.
- Executing a task when a requested limit cannot be enforced.

### 11.4 Acceptance criteria

Task execution is not "ready" merely because a task runs. It requires tests
proving sandbox isolation, resource enforcement, refusal when enforcement is
unavailable, timeout and process-tree kill, output bounds, credential
inaccessibility, audit events and the local kill switch.

---

## 12. Not supported versus deferred features

### 12.1 Not supported

These are deliberately excluded. They are not planned for v1 and must not be
advertised.

| Feature | Status |
|---|---|
| Anonymous worker registration | Not supported; enrollment is required. |
| Treating a worker ID as a password or secret | Not supported. |
| Plaintext Coordinator credential storage | Not supported. |
| Credentials in URLs, query strings or logs | Not supported. |
| Disabling TLS certificate validation | Not supported. |
| Plain HTTP on a non-loopback address | Not supported. |
| Automatic anonymous re-enrollment | Not supported. |
| Worker credential used for admin operations | Not supported. |
| Admin credential used for worker heartbeats | Not supported. |
| Enrollment token used as a worker or admin credential | Not supported. |
| JWT-based worker authentication | Not supported; v1 uses opaque bearer tokens. |
| Public worker read endpoints in v1 | Not supported; reads are admin-only. |
| Remote shell or arbitrary command execution | Not supported. |
| Task execution without a sandbox | Not supported. |
| Coordinator override of local resource policy | Not supported. |
| Online unauthenticated admin-token reset | Not supported. |
| Legal or regulatory compliance guarantees | Not provided. |
| Production readiness or a security certification | Not claimed. |

### 12.2 Deferred / optional

These are not in v1. They may be added later, but must not be described as
current or promised protections.

| Feature | Status |
|---|---|
| Worker credential rotation and automatic expiry | Deferred / optional. Revocation and re-enrollment are the v1 lifecycle. |
| Named multi-admin identities and attribution | Deferred / optional. V1 has one admin token. |
| Mutual TLS for workers | Deferred / optional. |
| OS keyring, Windows DPAPI or equivalent secret stores | Deferred / optional. File permissions are the v1 protection. |
| Request signing with timestamps and nonces | Deferred / optional. Bearer replay remains a risk. |
| Server-side credential pepper (HMAC key) | Deferred / optional. |
| External tamper-evident audit storage | Deferred / optional. |
| Distributed rate limiting or shared sessions | Deferred / optional. |
| Multiple Coordinator processes, replication or high availability | Deferred / optional. |
| CRL/OCSP revocation for the private CA | Deferred / optional. |
| Public CA automation | Deferred / optional; manual trust is acceptable for v1. |
| Multi-tenant accounts, quotas and billing | Deferred / optional. |
| Single sign-on, OAuth or social login | Deferred / optional. |

---

## 13. Implementation status, migration and acceptance tests

### 13.1 Status summary

| Area | Current state | Proposed v1 direction |
|---|---|---|
| Request validation | Implemented | Keep and extend. |
| Worker ID | Implemented as a hashed identifier with a random fallback | Keep as an identifier only. |
| Registration | Admin-issued, worker-ID-bound one-time enrollment token | Keep single-use and atomic. |
| Heartbeats | Scoped worker bearer credential | Keep bound to one worker and revocable. |
| Read endpoints | Admin-only | Keep admin authorization required. |
| Worker self-status reads | Public today as part of listing | Planned: not available to workers in v1. |
| Credentials | Three opaque token types; SHA-256 hashes at rest | Protect issuance, storage and recovery. |
| Worker credential expiry | None | Explicit revocation and deliberate re-enrollment. |
| Revocation | Per-worker revocation and admin rotation | Keep offline recovery deliberate. |
| Worker persistence | SQLite migrations, WAL, transactions, process lock and security tables | Add documented restore procedure. |
| Transport | Literal loopback HTTP only; remote requests require HTTPS and allowlisted Host | Operator configures server certificates; network deployment remains unreviewed. |
| Coordinator identity | Agent verifies HTTPS certificate and hostname; optional CA bundle | Document CA issuance and rotation. |
| Rate limiting | In-process per-peer/per-credential sliding windows | Load test limits; they reset on process restart. |
| Audit logging | Redacted security events with bounded rows; no per-heartbeat flood | External tamper protection remains deferred. |
| Local policy | Advisory limits | Planned: locally enforced policy; Coordinator cannot override. |
| Task execution | Does not exist | Planned: declarative, locally validated, sandboxed. |

### 13.2 Migration from anonymous registration

The transition to authentication is a **deliberate breaking change**.

- There is **no anonymous compatibility fallback**.
- Existing agents must be upgraded and deliberately enrolled.
- Do not leave the old unauthenticated registration or heartbeat endpoints
  enabled merely to preserve compatibility.
- A coordinated upgrade sequence is required. One practical order is:
  1. Prepare the new Coordinator and the new Agent binaries.
  2. Stop old agents and the old Coordinator.
  3. Start the new Coordinator with persistent storage and no anonymous fallback.
  4. Bootstrap the admin credential with the offline administrative command.
  5. Create a single-use enrollment token for each existing worker, bound to its
     worker ID. Workers persisted by Phase 2B.1 already have worker records; the
     credential tables are added later, so re-enrollment claims the existing
     record rather than creating a duplicate.
  6. Start each new agent with its enrollment token.
  7. Verify authenticated heartbeats and admin-only reads.
- **Rollback implication:** reverting the Coordinator to the old code would
  restore an unauthenticated API and should not be done on a reachable network.
  If rollback is unavoidable, isolate the network, treat it as a security
  regression, and re-enroll after re-upgrading.
- A one-time administrator-approved migration window may be used to enroll
  existing workers, but it must still use enrollment tokens. It must not reopen
  anonymous registration.

### 13.3 Security acceptance-test checklist

Before any control is described as implemented, the following should be tested
or explicitly marked untested:

- [ ] Worker, admin and enrollment tokens have distinct prefixes and stores.
- [ ] A worker token is rejected on admin routes.
- [ ] An admin token is rejected on heartbeat routes.
- [ ] An enrollment token cannot authenticate as a worker or admin.
- [ ] Tokens contain at least 256 bits of randomness and use a CSPRNG.
- [ ] Only SHA-256 hashes are stored; no plaintext token is in the database.
- [ ] Enrollment is single-use under concurrent requests.
- [ ] Enrollment expires at approximately 15 minutes using Coordinator time.
- [ ] Real-worker enrollment is bound to the expected worker ID.
- [ ] Re-enrollment replaces a revoked or absent credential for an existing
      worker and never creates a duplicate worker or a second active credential.
- [ ] Enrollment for a worker that already has an active credential is rejected
      with `409` and does not overwrite it.
- [ ] Lost enrollment response recovery is documented and works.
- [ ] `--once` persists the credential before exiting.
- [ ] Worker credential revocation takes effect on the next request.
- [ ] Worker credentials do not expire automatically in v1.
- [ ] Admin bootstrap, offline recovery and rotation work without a default
      credential.
- [ ] All credential failures return generic `401` with no token details.
- [ ] `404` after authentication represents a missing worker record, not a
      credential oracle.
- [ ] Database loss produces `401`, not silent re-enrollment.
- [ ] Agent does not automatically re-enroll after `401` or `404`.
- [ ] Agent respects `Retry-After` on `429` and uses bounded backoff.
- [ ] SQLite persists workers and credentials across restart.
- [ ] Migrations are versioned, transactional and fail closed.
- [ ] Corruption and migration failure prevent startup rather than silently
      resetting data.
- [ ] Restore revokes worker credentials and unused enrollment tokens and rotates
      the admin token.
- [ ] Post-restore re-enrollment claims the retained worker record instead of
      creating a duplicate.
- [ ] WAL and sidecar files are protected.
- [ ] TLS verification, hostname/SAN verification and IP SANs work.
- [ ] `trust_env=False` is effective; proxy and CA environment variables do not
      change routing or trust.
- [ ] Redirects are not followed for authenticated API requests.
- [ ] No `verify=False` path exists.
- [ ] Plain HTTP is accepted only for literal loopback addresses.
- [ ] Credential files use platform-appropriate permissions and atomic writes.
- [ ] Credentials do not appear in argv, logs, errors or ordinary environment
      variables.
- [ ] Audit events do not contain secrets and do not log every heartbeat.
- [ ] Rate limits return `429` with `Retry-After` and do not break legitimate
      heartbeats.
- [ ] `/docs`, `/redoc` and `/openapi.json` are disabled or admin-protected
      outside development.
- [ ] `/health` exposes only minimal static status.
- [ ] No anonymous registration or heartbeat endpoint remains enabled.

---

## 14. Related documents

- [SECURITY.md](../SECURITY.md) — security policy and reporting.
- [docs/THREAT_MODEL.md](THREAT_MODEL.md) — assets, trust boundaries, attack
  scenarios and planned mitigations.
- [docs/API.md](API.md) — current endpoint reference.
- [docs/WORKER_AGENT.md](WORKER_AGENT.md) — current agent behaviour and
  configuration.
- [README.md](../README.md) — project overview and current status.

---

## 15. No security guarantee

This document describes a proposed architecture. It is not a guarantee that the
implementation will be secure, that every threat is covered, or that the project
is suitable for production. Completing the implementation will reduce specific
risks; it will not eliminate them. OpenCompute remains an early-alpha project.

A design requirement is not an implemented control, and an implemented control is
not a security guarantee.
