# Security Policy

## Project status: Early Alpha

OpenCompute is an early-alpha, experimental project. It is **not ready for
production use** and is **not safe for untrusted networks**.

The Coordinator and Worker Agent currently have:

- No authentication or authorization.
- No cryptographic verification of worker identity.
- No enrollment process or per-worker credentials.
- No distinct worker, admin or enrollment token types.
- No admin-only read policy; worker listing and detail routes are public.
- No persistent identity or credential storage.
- No credential file on the Agent and no backup/restore security procedure.
- No guaranteed secure multi-machine communication (plain HTTP by default).
- No rate limiting, request body size limit, or structured audit log.
- No task execution, task sandbox, or remote command interface.
- Resource limits that are advisory, not enforced.
- No implemented migration path away from anonymous registration.

Run OpenCompute only on localhost or a trusted network you control. Do not
expose it to the public internet and do not run untrusted workloads. See the
[README](README.md) and [threat model](docs/THREAT_MODEL.md) for details.

The [security architecture](docs/SECURITY_ARCHITECTURE.md) describes the
**proposed v1** design: distinct worker, admin and enrollment token types;
admin-only worker reads; atomic single-use enrollment; SHA-256 credential hashes;
no automatic worker credential expiry; SQLite persistence; backup and restore as
a security event; and verified HTTPS outside literal loopback addresses. A worker
with an active credential cannot be enrolled again; re-enrollment replaces a
revoked or absent credential on the existing worker record. The reverse-proxy
backend hop must also use TLS or OS-protected local IPC. The document is
documentation only. None of those controls is implemented yet, and it must not be
read as a claim that OpenCompute is secure. Adopting the design is a deliberate
breaking change with no anonymous fallback.

This policy is provided for information only. It is not a legal document and
does not create any obligation to provide support, fixes or response times.

## Supported versions

Only the latest commit on the `main` branch is supported. There are no
maintained release branches, security backports or long-term support versions
yet.

## Reporting a vulnerability

Please report security issues privately. Do **not** open a public issue, pull
request, discussion or social-media post that describes an exploitable
vulnerability before the maintainers have had a chance to investigate it.

Preferred channel:

1. Use GitHub's private vulnerability reporting for this repository if it is
   available (the **Security** tab → **Report a vulnerability**). Maintainers
   should enable this feature so the channel works.
2. If private vulnerability reporting is not enabled, contact the maintainer
   through the contact methods listed on the
   [GitHub profile](https://github.com/jakubhegr18-design) and ask for a private
   channel. Do not send exploit details in a public message.

Please include, where possible:

- A description of the issue and its potential impact.
- Steps to reproduce or a minimal proof of concept.
- Affected files, endpoints or versions.
- Any conditions required to trigger the issue.
- Suggested mitigation, if you have one.

## What to expect

Security reports are reviewed on a **best-effort basis** by the maintainers.
There is currently no dedicated security team, no bug bounty and no guaranteed
response or fix time. Reporting a vulnerability does not guarantee that it will
be fixed, and does not create a contractual relationship.

We will try to:

- Acknowledge and assess the report when time allows.
- Avoid disclosing details publicly before a fix or mitigation is available.
- Credit reporters if they wish to be credited.

## Scope

In scope:

- The Coordinator HTTP API.
- The Worker Agent.
- Hardware detection and resource sampling.
- Configuration handling and repository tooling.

Out of scope:

- Vulnerabilities in third-party dependencies (report them upstream, but let us
  know if OpenCompute needs to react).
- Issues that require an already-compromised local machine, administrator
  access or physical access.
- Social engineering and denial-of-service attacks against infrastructure we do
  not operate.

## Safe harbour

We will not pursue legal action against researchers who report vulnerabilities
in good faith, avoid privacy violations, avoid data destruction, and do not
exploit a finding beyond what is needed to demonstrate it. This statement is
not a legal guarantee and does not override applicable law.

## No security claims

Completing this policy, the accompanying threat model, or the proposed security
architecture does **not** make OpenCompute secure. These documents record known
limitations and intended controls so users can make informed decisions. A
design document is not an implemented safeguard.
