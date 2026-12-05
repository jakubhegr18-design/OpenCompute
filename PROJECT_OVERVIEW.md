# OpenCompute — Project Overview

_Last updated: 5 December 2026_

## 1. What is OpenCompute?

OpenCompute is an early-stage, open-source Python project exploring how multiple computers could contribute spare computing resources to AI workloads.

The long-term vision is a system in which a Coordinator understands the capabilities and current availability of participating computers (workers), selects suitable workers for workloads, and eventually integrates existing AI inference engines. A later research goal is to investigate whether multiple computers can cooperate on one model or inference request.

**Current reality:** OpenCompute is a prototype for worker registration, health monitoring, hardware detection, and resource reporting. It does not yet assign tasks, execute workloads, route inference requests, or run AI inference.

The project is developed incrementally. Persistence and security must be implemented and tested before real multi-computer use.

## 2. Goals and principles

Long-term goals:

- Discover and register participating computers.
- Inventory CPU, RAM, GPU, VRAM, models, and inference engines.
- Monitor changing resource availability.
- Route separate requests to suitable workers.
- Respect each computer owner's local resource and participation policies.
- Integrate existing inference engines through adapters.
- Research distributed inference across multiple computers.
- Measure resource and energy use transparently where reliable measurement is possible.

Guiding principles:

1. **Owner control:** Each computer owner decides whether and how their computer participates.
2. **Security first:** Do not expose the current prototype to untrusted networks.
3. **Incremental development:** Implement one reviewed phase at a time.
4. **Reuse:** Prefer integrating mature inference engines over rewriting them.
5. **Honest claims:** Clearly distinguish implemented, planned, measured, and estimated capabilities.
6. **No arbitrary remote code execution:** The Coordinator must not become a remote shell on worker machines.

### Request routing versus distributed inference

These are separate technical goals.

- **Request routing:** Different requests are sent to different workers. This is the more achievable first step.
- **Distributed inference:** Multiple computers cooperate to execute one model or request, potentially using pipeline or tensor parallelism. This is substantially harder and requires research into communication overhead, synchronization, partitioning, and failure handling.

Do not treat distributed inference as a simple extension of request routing.

## 3. Development environment

Known development environment:

- Windows 11
- Python 3.14.4
- VS Code, Git, GitHub, OpenCode, and Codex Desktop
- Main development computer: PC1
- Project directory: `C:\Users\petrh\Documents\OpenCompute`
- Virtual environment: `.venv`
- Git branch: `main`
- Repository: https://github.com/jakubhegr18-design/OpenCompute

PC1 currently hosts both Coordinator and Worker Agent for local development. Use local tests and simulated workers first. Do not assume another physical computer is available.

Typical PowerShell commands:

```powershell
cd C:\Users\petrh\Documents\OpenCompute
.\.venv\Scripts\Activate.ps1
python -m pytest -q
ruff check .
git status
git log -1 --oneline
```

Always inspect the actual repository and its current instructions before relying on this overview.

## 4. Current architecture

### Coordinator — `opencompute/coordinator/`

A FastAPI service responsible for:

- Worker registration and validation.
- Worker lookup and listing.
- Filtering workers by online/offline status.
- Receiving heartbeats.
- Marking workers offline when heartbeats become stale.
- Health endpoint.

The Coordinator uses a `WorkerStore` abstraction with an in-memory implementation. **Worker state is lost when the Coordinator restarts.** SQLite persistence is the next planned implementation phase.

Important API routes:

| Method | Route | Purpose |
|---|---|---|
| GET | `/health` | Coordinator health |
| POST | `/api/v1/workers` | Register a worker |
| GET | `/api/v1/workers` | List workers; optional status filter |
| GET | `/api/v1/workers/{worker_id}` | Get worker details |
| POST | `/api/v1/workers/{worker_id}/heartbeat` | Receive heartbeat |

Preserve existing API behaviour unless an intentional change is reviewed and approved.

### Worker Agent — `opencompute/agent/`

The Agent runs on a participating computer. It currently:

1. Detects hardware at startup.
2. Maps detected information to the Coordinator registration schema.
3. Registers the worker.
4. Sends periodic heartbeats.
5. Includes live resource metrics in heartbeats.
6. Retries transient registration failures with bounded retry behaviour.
7. Attempts registration again if a heartbeat returns 404 after a Coordinator restart.
8. Handles Ctrl+C cleanly.

The Agent runs in the foreground; it is not currently a Windows service or daemon. A duplicate registration response (409) stops startup with a non-zero exit. The current Coordinator schema reports only the first detected GPU, although the hardware detector can find multiple GPUs.

The Agent does not execute tasks or perform inference.

### Hardware detection — `opencompute/hardware/`

Standalone detection currently covers:

- CPU model and physical/logical core counts.
- Total, available, and used system RAM and utilization.
- NVIDIA GPU model, VRAM, and available utilization metrics.

GPU detection attempts NVML if available, otherwise uses a fixed read-only `nvidia-smi` query with a timeout. Detection is fault-isolated: unavailable values are reported as null rather than fabricated.

Run it with:

```powershell
python -m opencompute.hardware
```

Limitations include NVIDIA-focused GPU support, snapshot rather than continuous hardware inventory, no comprehensive GPU temperature/power/per-process monitoring, and a one-GPU Coordinator registration schema.

### Live resource monitoring

Phase 3.3 added live CPU, RAM, GPU, and VRAM sampling and advisory thresholds. These influence the reported `accepting_tasks` flag.

**The limits are advisory, not hard operating-system enforcement.** They do not throttle applications, reserve resources, kill processes, or guarantee that future workloads stay within limits.

## 5. Implemented functionality and limitations

Implemented in the prototype:

- FastAPI Coordinator and worker registration API.
- Worker listing, detail lookup, status filtering, and heartbeats.
- Background offline detection.
- CPU/RAM/NVIDIA GPU hardware detection.
- Worker Agent registration and periodic heartbeats.
- Live resource sampling and advisory limits.
- Automated tests, Ruff checks, security documentation, and dependency vulnerability scanning workflow.

Not implemented:

- Persistent worker storage.
- Authentication or authorization.
- Worker credentials, enrollment tokens, or administrator bootstrap.
- TLS or built-in encrypted communication.
- Coordinator identity pinning.
- Rate limiting or security audit logging.
- Task assignment, scheduling, execution, or sandboxing.
- Model and inference-engine inventory.
- AI inference integration or distributed inference.
- Dashboard.
- Hard local enforcement of resource limits.
- Production-ready multi-user or public-network security.

The README warns that the project is not safe for real use or untrusted network exposure. Keep development on localhost or within a controlled environment as documented.

## 6. Security architecture and owner control

The repository includes:

- `SECURITY.md`
- `docs/THREAT_MODEL.md`
- `docs/SECURITY_ARCHITECTURE.md`

The security architecture is a **proposed specification**, not proof that its protections are already implemented.

Important design requirements include:

- Distinct worker, administrator, and enrollment credential types.
- High-entropy opaque credentials, with credential hashes stored at rest.
- Short-lived, single-use enrollment tokens and atomic enrollment operations.
- Re-enrollment only when the old worker credential is revoked or absent, preserving the worker record and history.
- Authentication, then authorization, then resource resolution.
- Versioned SQLite migrations, transactional writes, and fail-closed startup.
- Protection of the database and SQLite sidecar files.
- Secure Agent credential-file handling and restrictive OS permissions.
- Verified HTTPS for non-development communication.
- No production plaintext HTTP exception just because a reverse proxy connects to loopback; protect the proxy-to-Coordinator hop or use protected local IPC.
- Worker-local policy that the Coordinator cannot override.
- No arbitrary remote code execution.

Before real workloads or LAN deployment, implement and test the required authentication, authorization, transport protection, local policy enforcement, isolation, revocation, and abuse-prevention controls.

Each worker owner should be able to opt in, pause, stop, disconnect, set local limits, and reject work that violates local policy. The Coordinator must not override those decisions.

## 7. Roadmap

The roadmap is a guide; inspect the current repository and approved architecture before acting.

### Completed milestones (as previously reported)

- Phase 1: Development environment and project skeleton.
- Phase 2 initial work: Coordinator registration API, heartbeats, and offline detection.
- Phase 3.1: Hardware detection.
- Phase 3.2: Worker Agent.
- Phase 3.3: Live resource monitoring and advisory limits.
- Phase 3.4 Part 1: Security foundation documentation and dependency scanning.
- Phase 3.4 Part 2A: Security architecture and aligned documentation.

### Next: persistence and security phases

- **Phase 2B.1:** SQLite persistence for the Coordinator's worker registry.
- Phase 2B.2: Credential primitives.
- Phase 2B.3: Credential schema.
- Phase 2B.4: Administrator bootstrap CLI.
- Phase 2B.5: Persistence/security regression integration.
- Phase 2C: Authenticated enrollment and Agent credential storage.
- Phase 2D: Authentication and authorization.
- Phase 2E: TLS.
- Phase 2F: Abuse prevention, audit, and local policy.
- Phase 2G: Task-execution readiness review only; not task execution.

### Later capabilities

- Phase 4: Worker simulation and broader local multi-worker testing.
- Phase 5: Intelligent task routing based on hardware, live availability, models, engines, workload requirements, and latency.
- Phase 6: Secure multi-computer networking, only after required security controls.
- Phase 7: AI inference integration, initially evaluating Ollama, then llama.cpp and possibly LocalAI.
- Phase 8: Research and implementation of distributed inference.
- Phase 9: Eco Mode and transparent resource/energy measurement.
- Phase 10: Dashboard.

Do not rush into inference. Persistence, security, local policy, model inventory, and scheduling are prerequisites.

## 8. Phase 2B.1 — immediate next task

The immediate next task is to prepare and review a **read-only implementation plan** for SQLite persistence.

The plan should inspect the actual `WorkerStore`, registry, API, Coordinator lifecycle, tests, Agent compatibility, and security architecture. It should cover:

1. SQLite schema, constraints, and indexes.
2. Versioned migrations and failure behaviour.
3. Replacing the in-memory store while preserving API behaviour.
4. Transactions, including `BEGIN IMMEDIATE` where required.
5. WAL mode, busy timeout, connection ownership, and thread safety.
6. Database location, configuration, and Windows file permissions.
7. Startup, dependency injection, monitor integration, and graceful shutdown.
8. Persistence of registration, heartbeat, online/offline state, and reactivation.
9. Worker Agent compatibility.
10. Temporary-database tests for restarts, concurrency, rollback, and migration failures.
11. File-by-file changes, risks, trade-offs, and acceptance criteria.

Prefer Python's built-in `sqlite3` unless a concrete requirement justifies another dependency.

Planning restrictions: do not modify or create files, install dependencies, implement features, stage, commit, or push. After the plan is reviewed, implementation must receive separate explicit approval.

## 9. Development workflow for Codex and OpenCode

This section is the working agreement for AI coding assistants used on OpenCompute. It applies to Codex Desktop, OpenCode, and any other coding agent. The project owner is learning programming, so explanations must be clear, friendly, and step-by-step. Prefer one small, verifiable task at a time.

### 9.1 Source of truth and initial inspection

Before doing any work:

1. Read this overview, `README.md`, the repository's development instructions (such as `AGENTS.md`, if present), and the documentation relevant to the task.
2. Inspect the actual source code and tests involved. Do not assume that this overview is perfectly current.
3. Check the current branch, latest commit, configured remotes, and working-tree status.
4. Identify uncommitted changes and files that the user may already be editing. Do not overwrite, discard, or reformat unrelated work.
5. Check the Python version, virtual environment, and existing project tooling before running commands.
6. Summarize the current implementation and relevant constraints before proposing changes.

Useful read-only PowerShell commands:

```powershell
git status --short --branch
git branch --show-current
git log -1 --oneline
git remote -v
python --version
python -m pytest -q
ruff check .
```

Run project commands from the repository root. Activate the existing virtual environment when appropriate:

```powershell
cd C:\Users\petrh\Documents\OpenCompute
.\.venv\Scripts\Activate.ps1
```

If a command fails, explain what failed and why. Do not silently switch environments, install packages, or make unrelated configuration changes.

### 9.2 Plan before implementation

For every non-trivial task, first provide a short plan that includes:

- The goal and what is explicitly out of scope.
- What the current code does.
- The files expected to change and why.
- The proposed design and important alternatives.
- Compatibility, security, data-loss, and migration risks.
- Tests to add or update.
- Acceptance criteria that can be checked objectively.

Wait for explicit approval before implementing a plan when the user has asked for planning or review only. A request to inspect, investigate, explain, or plan is not permission to edit files.

If a task is genuinely tiny and unambiguous, explain the intended change briefly and keep the work narrowly scoped.

### 9.3 Scope and change control

- Work only on the task and phase the user approved.
- Do not silently add features, refactor unrelated code, rename public APIs, or change defaults.
- Preserve existing API contracts and Worker Agent compatibility unless the user approves a deliberate breaking change.
- Prefer the smallest maintainable change that meets the acceptance criteria.
- Avoid new dependencies unless they solve a demonstrated need. Explain the trade-off first.
- Do not weaken validation, security checks, TLS verification, local resource policy, or tests to make an implementation pass.
- Do not add task execution, remote shell functionality, arbitrary code execution, or inference features unless explicitly in scope and supported by the security design.
- Keep documentation aligned with actual behaviour. Label planned or proposed protections as such; never describe them as implemented prematurely.
- If repository evidence conflicts with this overview, report the discrepancy and use the actual code and approved project documentation as the basis for the plan.

### 9.4 Implementation and testing discipline

When implementation is approved:

1. Make changes in small logical steps.
2. Follow existing project structure, naming, typing, validation, and error-handling conventions.
3. Add or update tests for normal behaviour, invalid input, failure paths, and relevant regressions.
4. Prefer deterministic tests. Avoid relying on real network services, real hardware, or timing-sensitive sleeps when a test double or injected clock is practical.
5. Use temporary directories and temporary databases for persistence tests; do not alter real user data.
6. Check concurrency, rollback, restart, and migration behaviour when relevant.
7. Run focused tests first, then the full test suite and Ruff checks when practical.
8. Inspect the final diff for accidental changes, secrets, generated files, unrelated formatting, and misleading documentation.
9. Report any test or tool that could not be run. Never claim a check passed if it was not run.

Typical verification commands:

```powershell
python -m pytest -q
ruff check .
git diff --check
git status --short
git diff --stat
git diff
```

Do not automatically format the entire repository if that would modify unrelated files. Format only the files in scope unless the user approves broader formatting.

### 9.5 Git, commits, and pushes

Git operations must be handled conservatively:

- Never commit or push unless the user explicitly authorizes that action.
- Do not stage files automatically as part of ordinary implementation.
- Before a commit, show which files will be included and the proposed commit message.
- Before a push, verify the target branch and remote and explain what will be published.
- Do not amend commits, force-push, rebase shared history, reset, clean, or delete branches unless the user separately and explicitly authorizes the exact operation.
- Never discard user changes to obtain a clean working tree.
- Do not claim a change is on GitHub until the remote operation has succeeded and the resulting commit is verified.
- After an authorized commit or push, report the commit SHA, branch, files changed, and resulting repository state.

### 9.6 Security and privacy requirements

Security is a design constraint, not a cleanup task to postpone:

- Follow `docs/SECURITY_ARCHITECTURE.md` and `docs/THREAT_MODEL.md`.
- Treat the architecture document as a specification for planned controls, not evidence that they already exist.
- Fail closed when authentication, authorization, credential validation, or secure transport is required but unavailable.
- Never introduce anonymous fallback access to make upgrades easier.
- Never disable TLS certificate verification or use `verify=False`.
- Do not log, print, commit, or expose tokens, passwords, private keys, prompts, or other secrets.
- Do not put credentials in command-line arguments, screenshots, example configuration, or test output.
- Do not expose the Coordinator to a LAN, public internet, or untrusted clients while required security controls remain unimplemented.
- Keep worker-owner consent and locally enforced resource policy authoritative. The Coordinator must not override local policy.
- Avoid collecting or retaining more worker or user data than the feature requires.
- For security-sensitive design changes, explain the threat addressed, failure modes, and tests before implementation.

### 9.7 Communication style

The coding assistant should:

- Explain unfamiliar terms in plain language.
- Give exact Windows PowerShell commands when the user needs to run something.
- Present commands in small groups and explain what each group does.
- Clearly distinguish a command that only reads information from one that changes files or Git state.
- Avoid unnecessary jargon, hype, sales language, and long lists of speculative future features.
- Be honest about uncertainty and limitations.
- Ask one focused question if a missing decision blocks safe progress; otherwise make a conservative assumption and state it.
- End with the concrete result and the single next useful step, not a large unsolicited menu.

### 9.8 Recommended task prompt format

When preparing a prompt for Codex or OpenCode, use this structure:

```text
Task:
[One specific goal.]

Context:
[Relevant current architecture and files to inspect.]

Scope:
[What may be changed.]

Out of scope:
[What must not be changed or implemented.]

Rules:
- Inspect the repository and current Git state first.
- Follow the repository instructions and security architecture.
- Do not expand the scope or add dependencies without approval.
- Do not commit or push.

Process:
1. Summarize the current behaviour.
2. Present a file-by-file plan.
3. Implement only after approval (omit this step for read-only tasks).
4. Run the relevant tests and lint checks.
5. Inspect and summarize the final diff.

Acceptance criteria:
[Observable conditions that must be met.]

Final report:
- What changed (or what was inspected).
- Files affected.
- Tests and commands run, with exact results.
- Limitations and remaining risks.
- Git branch, commit, and working-tree state.
```

For a read-only task, say this explicitly: **Do not create, edit, delete, stage, commit, or push any files. Do not install dependencies. Stop after presenting the findings and plan.**

For implementation, say exactly which approved task may be implemented and whether file edits are authorized. Treat commit and push authorization as separate decisions.

### 9.9 Current instruction for the next Codex task

The next task is the Phase 2B.1 SQLite persistence planning exercise described in Section 8. It is read-only. Codex should inspect the current repository, produce a file-by-file implementation plan with schema, migration, transaction, lifecycle, compatibility, and testing details, and then stop for review. It must not implement SQLite until the project owner explicitly approves the plan.

## 10. Research and technology direction

OpenCompute should be an orchestration layer with adapters for existing engines rather than a reinvention of inference runtimes.

Previously identified research candidates:

| Project | Possible relevance | Caution |
|---|---|---|
| NVIDIA PAIR | Discovery, pairing, whole-request routing | Does not automatically combine VRAM or split one model across nodes |
| exo | Distributed inference and model partitioning | Evaluate current maturity and compatibility |
| Petals | Distributed transformer inference | Check current maintenance and compatibility |
| Ollama | Local model serving | Candidate for first inference integration |
| llama.cpp | CPU/GPU inference and quantization | Candidate for another engine adapter |
| LocalAI | Local model-serving API | Optional candidate |
| Ray | Distributed execution infrastructure | May add unnecessary complexity |
| Flower | Distributed ML infrastructure | More relevant to distributed ML workflows |

These are research candidates, not current OpenCompute dependencies or integrations. Before adopting anything, check its current API, maintenance, security, compatibility, operational requirements, and license.

Hardware alone cannot establish whether a worker can run a model. Future capability inventory should include model identifiers/versions, quantization, memory needs, supported engines and backends, context/workload constraints, current available resources, and owner permission.

## 11. Eco Mode and measurement

Potential future Eco Mode capabilities:

- Idle-only participation schedules.
- CPU/GPU/RAM resource caps.
- Preference for workers with sufficient spare capacity.
- Energy use measurement or estimation per task.
- Carbon-intensity-aware scheduling where reliable data exists.
- Clear distinction between measured values and estimates.

Do not claim that OpenCompute is green, carbon neutral, or eco-friendly without a documented and defensible measurement method, units, uncertainty, and source data.

## 12. Legal and licensing considerations

Open-source status and disclaimers do not automatically remove legal responsibilities.

Before public or commercial deployment:

- Review the project's license and third-party dependency licenses.
- Review model and inference-engine licenses separately.
- Document data handling and privacy practices.
- Assess applicable GDPR, EU cybersecurity, and product-liability obligations based on the project's actual role and distribution model.
- Obtain qualified Czech/EU technology legal advice before public or commercial launch.

This is a planning note, not legal advice or a guarantee of compliance. Verify current repository license and notice files rather than relying on old summaries.

## 13. What success looks like

Near term:

- Worker state survives Coordinator restarts.
- Existing API and Agent behaviour remain compatible.
- Migrations are safe and repeatable.
- Tests cover restart, concurrency, and failure behaviour.
- Security design remains consistent with implementation.

Medium term:

- Workers authenticate securely and communicate over protected channels.
- Owners can enforce local participation policy.
- Coordinator understands worker capabilities and availability.
- Model/engine inventory and a safe task lifecycle exist.

Long term:

- Suitable AI requests are routed to appropriate workers.
- Existing inference engines are integrated through maintainable adapters.
- Distributed inference is supported only where technically justified and validated.
- Resource and energy measurements are transparent.
- Users retain control over their computers and data.

---

**Status reminder:** OpenCompute is an early prototype, not a production-ready distributed AI platform. The next correct step is SQLite persistence planning and implementation, followed by the security phases before broader network exposure or real workload execution. Keep the project honest, secure, incremental, and understandable.
