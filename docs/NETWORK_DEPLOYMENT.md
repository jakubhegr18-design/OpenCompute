# Network deployment (Phase 6)

The current desktop launcher is deliberately loopback-only. A LAN deployment
must be an explicit server deployment with HTTPS; do not pass a LAN address to
`opencompute.desktop`.

## Required layout

1. Run the Coordinator on a dedicated host account with its default per-user
   SQLite directory.
2. Bootstrap the admin credential locally while the Coordinator is stopped:

   ```powershell
   python -m opencompute.coordinator.security_cli bootstrap-admin
   ```

3. Configure a real HTTPS listener with a certificate whose SAN contains the
   DNS name or IP address used by the agents. Use Uvicorn's TLS options or a
   reverse proxy that terminates TLS and protects the proxy-to-Coordinator hop
   with TLS or OS-protected local IPC.
4. Set `OPENCOMPUTE_ALLOWED_HOSTS` to an exact JSON array of the deployment
   hostnames/IPs. Forwarded headers are rejected by the application.
5. On each Worker Agent, use an `https://` URL and provide `--ca-bundle` for a
   private CA. The Agent verifies the certificate and hostname and disables
   environment proxy/CA overrides.
6. Create one admin-issued, worker-ID-bound enrollment token per worker. Paste
   it into the Agent prompt. Never put tokens in URLs, source files, service
   arguments, or logs.

Example direct Uvicorn command (certificate files are placeholders):

```powershell
$env:OPENCOMPUTE_ALLOWED_HOSTS = '["coordinator.home.arpa"]'
uvicorn opencompute.coordinator.main:app `
  --host 192.168.1.10 --port 8443 `
  --ssl-keyfile C:\OpenCompute\tls\coordinator.key `
  --ssl-certfile C:\OpenCompute\tls\coordinator.crt `
  --no-server-header
```

The exact Uvicorn deployment must also configure bounded header sizes,
connection limits, request timeouts and service supervision. Those controls are
outside the Python application and have not been validated as a production
profile here.

## Current limits

The Coordinator supports one process per SQLite database, 1 MiB request bodies,
and bounded in-process rate limits. Rate-limit state resets on restart. The
dashboard is an admin view only; it does not execute tasks or expose worker
credentials.

This is a development deployment guide, not a claim that OpenCompute is safe
for untrusted networks or public deployment.
