# OpenCompute Coordinator API

Base URL during local development: `http://127.0.0.1:8000`

Interactive documentation is disabled by default. To enable it for deliberate
local development, set `OPENCOMPUTE_DEVELOPMENT_DOCS=true` before starting the
Coordinator. Do not enable it as a production setting.

Authentication is implemented. Worker enrollment requires a one-time
enrollment token, heartbeats require that worker's credential, and worker reads
and administrative endpoints require the admin credential. The routing
recommendation remains advisory; it does not reserve capacity or execute tasks.
The current prototype is not ready for untrusted or public network deployment.

## First-time Coordinator setup

Create the initial admin credential while the Coordinator is stopped. The CLI
creates the database if needed and prints the credential once:

```powershell
python -m opencompute.coordinator.security_cli bootstrap-admin
```

Start the Coordinator on loopback. Then use the admin credential to create a
single-use enrollment token for the worker ID. The Worker Agent prompts for
that token securely on first enrollment and stores its worker credential in a
per-user protected file. Do not put either token in a URL or source file.

```powershell
$adminSecret = Read-Host "Admin credential" -AsSecureString
$admin = [pscredential]::new("OpenCompute", $adminSecret).GetNetworkCredential().Password
$headers = @{ Authorization = "Bearer $admin" }
$token = Invoke-RestMethod -Method Post `
  -Uri "http://127.0.0.1:8000/api/v1/admin/enrollments" `
  -Headers $headers -ContentType "application/json" `
  -Body '{"worker_id":"pc1"}'
python -m opencompute.agent --worker-id pc1
```

Paste `$token.enrollment_token` at the Agent prompt. Administrative routes and
worker reads use the `$headers` bearer credential. A home LAN setup needs
verified HTTPS at the Coordinator and Agent; keep development on loopback until
the deployment guidance and remaining hardening are complete.

Requests are limited to 1 MiB. Enrollment, authentication failures, and
authenticated requests have in-process rate limits. These limits reset when the
single Coordinator process restarts.

## Advisory worker routing

`POST /api/v1/workers/route` returns an eligible worker recommendation. It
does not create a task, reserve capacity, update worker state, or contact an
Agent. All inputs about hardware and load come from unauthenticated workers and
can be false; treat the result as a hint only.

Request fields are optional and default to no minimum. `min_cpu_cores` checks
reported logical cores. `min_ram_mb` and `min_vram_mb` check reported free
capacity using a fresh utilization sample. A measurement is fresh for at most
the configured heartbeat timeout; missing, future, timezone-naive or stale
samples cannot prove RAM or VRAM fit. `required_tags` filters on worker supplied
labels and does not verify installed models or engines.

```json
{
  "min_cpu_cores": 4,
  "min_ram_mb": 4096,
  "min_vram_mb": 2048,
  "required_tags": ["gpu"]
}
```

Candidates are online workers with `accepting_tasks: true` that meet the
requirements. They are ordered by the remaining headroom of the busiest fresh
CPU, RAM, GPU or VRAM measurement. Workers with no usable measurements remain
eligible when no RAM/VRAM fit was requested, but rank after workers with
measured headroom. Equal scores keep registration order. Excluded workers
include a reason; no fit returns `recommended_worker_id: null`.

Example response:

```json
{
  "recommended_worker_id": "pc1-sim-01",
  "candidates": [
    {
      "worker_id": "pc1-sim-01",
      "headroom_percent": 72.5,
      "unknown_metrics": ["gpu"]
    }
  ],
  "excluded": [],
  "advisory": true
}
```

## Data model

A worker sends its identity, a `simulated` flag, and its hardware description.

| Field | Type | Required | Rules |
|---|---|---|---|
| `worker_id` | string | yes | `^[a-z0-9][a-z0-9._-]{0,63}$`, unique |
| `display_name` | string | yes | 1–100 characters |
| `simulated` | boolean | yes | `true` for virtual workers, `false` for real computers |
| `hardware` | object | yes | see below |
| `tags` | array of strings | no | max 20; lowercase `a-z0-9._:-`, max 32 chars each |
| `limits` | object | no | self-imposed resource thresholds; defaults to 90% for each |
| `agent_version` | string | no | 1–50 characters |

`hardware`:

| Field | Type | Required | Rules |
|---|---|---|---|
| `cpu_model` | string | yes | 1–200 characters |
| `physical_cores` | integer | yes | ≥ 1 |
| `logical_cores` | integer | yes | ≥ `physical_cores` |
| `total_ram_mb` | integer | yes | ≥ 256 |
| `gpu_model` | string or null | no | 1–200 characters |
| `vram_mb` | integer or null | no | ≥ 0; requires `gpu_model` |

`limits`:

| Field | Type | Default | Meaning |
|---|---|---:|---|
| `max_cpu_percent` | number | `90` | Highest CPU utilization for accepting tasks |
| `max_memory_percent` | number | `90` | Highest RAM utilization |
| `max_gpu_percent` | number | `90` | Highest GPU utilization |
| `max_vram_percent` | number | `90` | Highest VRAM utilization |

Each limit must be greater than 0 and at most 100.

The Coordinator adds:

| Field | Meaning |
|---|---|
| `status` | `online` or `offline`; set by registration, heartbeats and the monitor |
| `metrics` | Most recent live resource sample, or `null` |
| `accepting_tasks` | `false` when the latest sample exceeds a declared limit; advisory |
| `registered_at` | UTC timestamp of first registration |
| `last_seen_at` | UTC timestamp of the last registration or heartbeat |

A worker becomes `offline` when no heartbeat arrives within the configured
timeout. A later heartbeat marks it `online` again.

Unknown fields are rejected (`422`) so typos fail loudly instead of being
silently ignored.

## Endpoints

### `GET /health`

Reports that the Coordinator process is alive.

- **200 OK**

```json
{ "status": "ok" }
```

### `POST /api/v1/workers`

Enroll a worker using the one-time token in the `Authorization: Bearer` header.
The response contains the worker's bearer credential exactly once; save it
securely. The Worker Agent does this automatically.

- **201 Created** — worker registered. `Location` header points to the new
  worker resource.
- **401 Unauthorized** — the enrollment token is missing, invalid, expired or
  bound to another worker ID.
- **409 Conflict** — the worker already has an active credential.
- **429 Too Many Requests** — the per-peer enrollment limit was reached.
- **503 Service Unavailable** — the 1,000-worker registry limit was reached.
- **422 Unprocessable Entity** — validation failed. FastAPI returns details for
  each invalid field.

Request:

```json
{
  "worker_id": "pc1-sim-01",
  "display_name": "Simulated RTX 4060 worker",
  "simulated": true,
  "hardware": {
    "cpu_model": "AMD Ryzen 5 5600 6-Core Processor",
    "physical_cores": 6,
    "logical_cores": 12,
    "total_ram_mb": 16384,
    "gpu_model": "NVIDIA GeForce RTX 4060",
    "vram_mb": 8188
  },
  "tags": ["gpu", "local"],
  "limits": {
    "max_cpu_percent": 90,
    "max_memory_percent": 90,
    "max_gpu_percent": 90,
    "max_vram_percent": 90
  },
  "agent_version": "0.1.0"
}
```

Response (`201`):

```json
{
  "worker_id": "pc1-sim-01",
  "display_name": "Simulated RTX 4060 worker",
  "simulated": true,
  "hardware": {
    "cpu_model": "AMD Ryzen 5 5600 6-Core Processor",
    "physical_cores": 6,
    "logical_cores": 12,
    "total_ram_mb": 16384,
    "gpu_model": "NVIDIA GeForce RTX 4060",
    "vram_mb": 8188
  },
  "tags": ["gpu", "local"],
  "limits": {
    "max_cpu_percent": 90,
    "max_memory_percent": 90,
    "max_gpu_percent": 90,
    "max_vram_percent": 90
  },
  "agent_version": "0.1.0",
  "status": "online",
  "metrics": null,
  "accepting_tasks": true,
  "registered_at": "2026-12-04T19:00:00Z",
  "last_seen_at": "2026-12-04T19:00:00Z"
}
```

### `GET /api/v1/workers`

List workers in registration order. Requires an admin bearer credential.

Optional query parameter:

| Parameter | Values | Meaning |
|---|---|---|
| `status` | `online`, `offline` | Return only workers in that state |

- **200 OK** — JSON array of worker objects (empty array if none).
- **422 Unprocessable Entity** — `status` is not `online` or `offline`.

Without `status`, the response is identical to earlier versions (backward
compatible).

### `GET /api/v1/workers/{worker_id}`

Return one worker. Requires an admin bearer credential.

- **200 OK** — worker object.
- **404 Not Found** — unknown ID.

```json
{ "detail": "Worker 'unknown' not found" }
```

### `POST /api/v1/workers/{worker_id}/heartbeat`

Record an authenticated heartbeat. The `Authorization` header must contain the
worker's bearer credential, and its worker ID must match the URL. The request
body is optional.

- **200 OK** — updated worker object. `last_seen_at` is refreshed and the
  worker is marked `online` if it had been offline.
- **404 Not Found** — the worker is not registered.
- **401 Unauthorized** — the credential is missing, revoked or bound to another
  worker.
- **429 Too Many Requests** — the per-credential limit was reached. Honor the
  `Retry-After` header.
- **422 Unprocessable Entity** — the optional metrics body is invalid.

```json
{ "detail": "Worker 'unknown' not found" }
```

Without a body, only `last_seen_at` and `status` change. With a body, the live
sample is stored and compared with the worker's limits:

```json
{
  "metrics": {
    "cpu_percent": 96.0,
    "memory_percent": 61.2,
    "memory_used_mb": 9950,
    "gpu_utilization_percent": 7.0,
    "vram_percent": 14.8,
    "vram_used_mb": 1210,
    "sampled_at": "2026-12-04T19:00:05Z"
  }
}
```

Every metric is optional, and `sampled_at` is required when `metrics` is
present. `null` means "not measured". The Coordinator sets `accepting_tasks` to
`false` when a measured value exceeds the corresponding limit; missing values
are ignored. If a heartbeat has no metrics, the previous sample and
`accepting_tasks` flag are kept.

Limits are advisory: the Coordinator records the flag and offers the read-only
recommendation endpoint, but it does not assign tasks, reserve capacity or
throttle work.

Heartbeats are safe to send concurrently. The store updates `last_seen_at`,
metrics and status atomically, so a heartbeat cannot be lost to a simultaneously
running offline sweep.

## Configuration

| Environment variable | Default | Meaning |
|---|---:|---|
| `OPENCOMPUTE_HEARTBEAT_TIMEOUT_SECONDS` | `15` | Seconds without a heartbeat before a worker becomes offline |
| `OPENCOMPUTE_MONITOR_INTERVAL_SECONDS` | `5` | Seconds between offline-detection sweeps |
| `OPENCOMPUTE_MONITOR_ENABLED` | `true` | Set to `false` to disable the background monitor |
| `OPENCOMPUTE_DATABASE_PATH` | Per-user application data directory | SQLite database file |
| `OPENCOMPUTE_DATABASE_BUSY_TIMEOUT_SECONDS` | `5` | Maximum SQLite lock wait |

Worker records and metrics persist across Coordinator restarts. On Windows the
default location is `%LOCALAPPDATA%\OpenCompute\Coordinator`; on Linux and
macOS it is `$XDG_STATE_HOME/opencompute/coordinator`, falling back to
`~/.local/state/opencompute/coordinator`. Set `OPENCOMPUTE_DATABASE_PATH` to
override the database file. Only one Coordinator process can own a database at
a time; an OS lock prevents a second instance from starting. The Windows
directory and SQLite files receive protected ACLs granting access only to the
Coordinator account. The override must point into a dedicated data directory;
the Coordinator refuses directories containing unrelated files. Startup fails
if ACL setup or verification fails.

Workers marked online before shutdown are set offline at startup and become
online again on their next heartbeat. Use SQLite's backup API for live backups;
copying only the database file while the Coordinator is running may omit WAL
data.

Offline detection is not instantaneous: a worker is marked offline after the
timeout **plus up to one sweep interval**. With the defaults, that is between
15 and 20 seconds after the last heartbeat.

Set the variables in the same PowerShell window before starting Uvicorn:

```powershell
$env:OPENCOMPUTE_HEARTBEAT_TIMEOUT_SECONDS = "5"
$env:OPENCOMPUTE_MONITOR_INTERVAL_SECONDS = "1"
uvicorn opencompute.coordinator.main:app --reload
```

The background monitor is a single asyncio task per Coordinator process. It
sweeps the store in bulk rather than creating one timer per worker, which keeps
the design practical for larger worker counts.

## Try it with Windows PowerShell

After completing the first-time setup above, start the Coordinator (in the
project folder):

```powershell
cd C:\Users\petrh\Documents\OpenCompute
.\.venv\Scripts\Activate.ps1
uvicorn opencompute.coordinator.main:app --reload
```

Leave that window running. Open a **second** PowerShell window.

### Register a simulated worker

An administrator must first issue a fresh token bound to this worker ID:

```powershell
$adminSecret = Read-Host "Admin credential" -AsSecureString
$admin = [pscredential]::new("OpenCompute", $adminSecret).GetNetworkCredential().Password
$adminHeaders = @{ Authorization = "Bearer $admin" }
$enrollment = Invoke-RestMethod -Method Post `
    -Uri "http://127.0.0.1:8000/api/v1/admin/enrollments" `
    -Headers $adminHeaders -ContentType "application/json" `
    -Body '{"worker_id":"pc1-sim-01"}'
$enrollmentHeaders = @{
    Authorization = "Bearer $($enrollment.enrollment_token)"
}
```

```powershell
$body = @{
    worker_id    = "pc1-sim-01"
    display_name = "Simulated RTX 4060 worker"
    simulated    = $true
    hardware     = @{
        cpu_model      = "AMD Ryzen 5 5600 6-Core Processor"
        physical_cores = 6
        logical_cores  = 12
        total_ram_mb   = 16384
        gpu_model      = "NVIDIA GeForce RTX 4060"
        vram_mb        = 8188
    }
    tags          = @("gpu", "local")
    limits        = @{
        max_cpu_percent    = 90
        max_memory_percent = 90
        max_gpu_percent    = 90
        max_vram_percent   = 90
    }
    agent_version = "0.1.0"
} | ConvertTo-Json -Depth 5

$worker = Invoke-RestMethod -Method Post `
    -Uri "http://127.0.0.1:8000/api/v1/workers" `
    -Headers $enrollmentHeaders `
    -ContentType "application/json" `
    -Body $body
$workerHeaders = @{
    Authorization = "Bearer $($worker.worker_credential)"
}
```

### Register a real worker with the Worker Agent

The Worker Agent detects this computer's hardware and fills in the registration
body automatically. Every heartbeat also carries a live resource sample. Keep
the Coordinator running and use a second window:

```powershell
cd C:\Users\petrh\Documents\OpenCompute
.\.venv\Scripts\Activate.ps1
python -m opencompute.agent --worker-id pc1 --display-name "PC1" --heartbeat-interval 5
```

Before starting the Agent for the first time, create a separate admin-issued
enrollment token bound to `pc1`; paste it at the Agent's secure prompt.

See [WORKER_AGENT.md](WORKER_AGENT.md) for options, environment variables and
failure behavior.

### List workers

```powershell
Invoke-RestMethod -Uri "http://127.0.0.1:8000/api/v1/workers" `
    -Headers $adminHeaders |
    Format-Table worker_id, display_name, simulated, status
```

### Get one worker

```powershell
Invoke-RestMethod -Uri "http://127.0.0.1:8000/api/v1/workers/pc1-sim-01" `
    -Headers $adminHeaders
```

### Send a heartbeat

```powershell
Invoke-RestMethod -Method Post `
    -Uri "http://127.0.0.1:8000/api/v1/workers/pc1-sim-01/heartbeat" `
    -Headers $workerHeaders
```

### Send a heartbeat with live metrics

```powershell
$heartbeat = @{
    metrics = @{
        cpu_percent             = 96.0
        memory_percent          = 61.2
        memory_used_mb          = 9950
        gpu_utilization_percent = 7.0
        vram_percent            = 14.8
        vram_used_mb            = 1210
        sampled_at              = (Get-Date).ToUniversalTime().ToString("o")
    }
} | ConvertTo-Json -Depth 3

Invoke-RestMethod -Method Post `
    -Uri "http://127.0.0.1:8000/api/v1/workers/pc1-sim-01/heartbeat" `
    -Headers $workerHeaders `
    -ContentType "application/json" `
    -Body $heartbeat |
    Select-Object worker_id, accepting_tasks, metrics
```

Register the worker with custom limits to see `accepting_tasks` change. For
example, register with `max_cpu_percent = 50` and send a sample above 50.

### Filter by status

```powershell
Invoke-RestMethod -Uri "http://127.0.0.1:8000/api/v1/workers?status=online" `
    -Headers $adminHeaders |
    Format-Table worker_id, display_name, simulated, status

Invoke-RestMethod -Uri "http://127.0.0.1:8000/api/v1/workers?status=offline" `
    -Headers $adminHeaders |
    Format-Table worker_id, display_name, simulated, status
```

### Watch a worker go offline and recover

For a quick demonstration, start the Coordinator with a 5-second timeout and a
1-second sweep interval (see **Configuration** above). Then:

```powershell
# 1. Confirm it is online.
Invoke-RestMethod -Uri "http://127.0.0.1:8000/api/v1/workers/pc1-sim-01" `
    -Headers $adminHeaders |
    Select-Object worker_id, status, last_seen_at

# 2. Wait longer than the timeout without sending a heartbeat.
Start-Sleep -Seconds 7

# 3. It is now offline.
Invoke-RestMethod -Uri "http://127.0.0.1:8000/api/v1/workers/pc1-sim-01" `
    -Headers $adminHeaders |
    Select-Object worker_id, status, last_seen_at

# 4. A heartbeat brings it back online.
Invoke-RestMethod -Method Post `
    -Uri "http://127.0.0.1:8000/api/v1/workers/pc1-sim-01/heartbeat" `
    -Headers $workerHeaders |
    Select-Object worker_id, status, last_seen_at
```

### Check the health endpoint

```powershell
Invoke-RestMethod -Uri "http://127.0.0.1:8000/health"
```

### See the duplicate-ID error

Issue a new token for the same worker ID and try to enroll again. The active
credential prevents replacement; `Invoke-RestMethod` throws on HTTP errors:

```powershell
try {
    $anotherToken = Invoke-RestMethod -Method Post `
        -Uri "http://127.0.0.1:8000/api/v1/admin/enrollments" `
        -Headers $adminHeaders -ContentType "application/json" `
        -Body '{"worker_id":"pc1-sim-01"}'
    $anotherHeaders = @{
        Authorization = "Bearer $($anotherToken.enrollment_token)"
    }
    Invoke-RestMethod -Method Post `
        -Uri "http://127.0.0.1:8000/api/v1/workers" `
        -Headers $anotherHeaders `
        -ContentType "application/json" `
        -Body $body
} catch {
    $_.Exception.Response.StatusCode.value__
    $_.ErrorDetails.Message
}
```

Expected: status `409` because the worker already has an active credential.
