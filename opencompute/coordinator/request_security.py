"""Small, single-process request guards for the Coordinator."""

from __future__ import annotations

import ipaddress
import logging
import time
from collections import OrderedDict, deque
from threading import Lock
from typing import Any
from urllib.parse import urlsplit

from starlette.types import ASGIApp, Message, Receive, Scope, Send

LOGGER = logging.getLogger(__name__)


class CoordinatorRequestGuard:
    """Apply an exact Host allowlist, local HTTP policy, and bounded body cap."""

    def __init__(
        self,
        app: ASGIApp,
        *,
        allowed_hosts: list[str],
        max_body_bytes: int,
    ) -> None:
        self.app = app
        self.allowed_hosts = {
            host.lower().strip().rstrip(".") for host in allowed_hosts
        }
        self.max_body_bytes = max_body_bytes
        self._rejected_request_audit = SlidingWindowLimiter(max_keys=10_000)
        self._enrollment_limiter = SlidingWindowLimiter(max_keys=10_000)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        host_headers = [
            value for name, value in scope["headers"] if name.lower() == b"host"
        ]
        host = (
            _host_name(host_headers[0].decode("latin-1"))
            if len(host_headers) == 1
            else None
        )
        if host is None or host.lower().rstrip(".") not in self.allowed_hosts:
            LOGGER.warning(
                "Rejected request with a disallowed or malformed Host header"
            )
            self._audit_rejection(scope, "host_header_rejected")
            await _send_error(send, 400, "Invalid Host header")
            return

        if any(
            name.lower() == b"forwarded" or name.lower().startswith(b"x-forwarded-")
            for name, _value in scope["headers"]
        ):
            self._audit_rejection(scope, "forwarded_header_rejected")
            await _send_error(send, 400, "Forwarded headers are not supported")
            return

        if scope.get("scheme") != "https" and not _is_literal_loopback_request(
            scope.get("client"), host
        ):
            self._audit_rejection(scope, "plaintext_http_rejected")
            await _send_error(send, 400, "Plain HTTP is allowed only on loopback")
            return

        if (
            scope.get("method") == "POST"
            and scope.get("path", "").rstrip("/") == "/api/v1/workers"
        ):
            client = scope.get("client")
            remote = client[0] if client else "unknown"
            minute_wait, minute_first = self._enrollment_limiter.check_with_state(
                "enrollment-minute", remote, limit=5, window_seconds=60
            )
            hour_wait, hour_first = self._enrollment_limiter.check_with_state(
                "enrollment-hour", remote, limit=20, window_seconds=3600
            )
            retry_after = minute_wait or hour_wait
            if retry_after is not None:
                if minute_first or hour_first:
                    self._audit_rejection(scope, "rate_limit_triggered")
                await _send_error(
                    send,
                    429,
                    "Too many requests",
                    headers=[
                        (b"retry-after", str(max(1, int(retry_after + 0.999))).encode())
                    ],
                )
                return

        length_values = [
            value
            for name, value in scope["headers"]
            if name.lower() == b"content-length"
        ]
        if len(length_values) > 1:
            await _send_error(send, 400, "Invalid Content-Length")
            return
        if length_values:
            try:
                declared_length = int(length_values[0])
            except ValueError:
                await _send_error(send, 400, "Invalid Content-Length")
                return
            if declared_length < 0:
                await _send_error(send, 400, "Invalid Content-Length")
                return
            if declared_length > self.max_body_bytes:
                await _send_error(send, 413, "Request body too large")
                return

        body = bytearray()
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            body.extend(message.get("body", b""))
            if len(body) > self.max_body_bytes:
                await _send_error(send, 413, "Request body too large")
                return
            if not message.get("more_body", False):
                break

        sent = False

        async def replay_body() -> Message:
            nonlocal sent
            if sent:
                return {"type": "http.request", "body": b"", "more_body": False}
            sent = True
            return {"type": "http.request", "body": bytes(body), "more_body": False}

        await self.app(scope, replay_body, send)

    def _audit_rejection(self, scope: Scope, event_type: str) -> None:
        application = scope.get("app")
        store = getattr(getattr(application, "state", None), "store", None)
        if store is None:
            return
        client = scope.get("client")
        remote = client[0] if client else "unknown"
        if (
            self._rejected_request_audit.check(
                event_type, remote, limit=1, window_seconds=60
            )
            is not None
        ):
            return
        try:
            from datetime import datetime, timezone

            store.append_audit_event(
                datetime.now(timezone.utc),
                event_type,
                None,
                remote,
                None,
                None,
            )
        except Exception:
            LOGGER.exception("Could not record a rejected request")


class SlidingWindowLimiter:
    """Thread-safe, bounded in-memory sliding-window rate limiter."""

    def __init__(self, *, max_keys: int = 10_000) -> None:
        self._max_keys = max_keys
        self._events: OrderedDict[tuple[str, str], deque[float]] = OrderedDict()
        self._logged: set[tuple[str, str]] = set()
        self._lock = Lock()

    def check(
        self,
        bucket: str,
        key: str,
        *,
        limit: int,
        window_seconds: float,
        now: float | None = None,
    ) -> float | None:
        """Return seconds until a retry is allowed, or ``None`` if accepted."""
        retry_after, _newly_limited = self.check_with_state(
            bucket,
            key,
            limit=limit,
            window_seconds=window_seconds,
            now=now,
        )
        return retry_after

    def check_with_state(
        self,
        bucket: str,
        key: str,
        *,
        limit: int,
        window_seconds: float,
        now: float | None = None,
    ) -> tuple[float | None, bool]:
        """Return wait time and whether this is the first block in this window."""
        if limit < 1 or window_seconds <= 0:
            raise ValueError("rate limit and window must be positive")
        current = time.monotonic() if now is None else now
        record_key = (bucket, key)
        cutoff = current - window_seconds
        with self._lock:
            events = self._events.pop(record_key, deque())
            while events and events[0] <= cutoff:
                events.popleft()
            if len(events) >= limit:
                retry_after = max(1.0, events[0] + window_seconds - current)
                self._events[record_key] = events
                first_block = record_key not in self._logged
                self._logged.add(record_key)
                return retry_after, first_block
            events.append(current)
            self._logged.discard(record_key)
            self._events[record_key] = events
            if len(self._events) > self._max_keys:
                evicted, _ = self._events.popitem(last=False)
                self._logged.discard(evicted)
            return None, False


async def _send_error(
    send: Send,
    status_code: int,
    detail: str,
    *,
    headers: list[tuple[bytes, bytes]] | None = None,
) -> None:
    body = ('{"detail":"' + detail + '"}').encode("utf-8")
    await send(
        {
            "type": "http.response.start",
            "status": status_code,
            "headers": [
                (b"content-type", b"application/json"),
                (b"content-length", str(len(body)).encode()),
                *(headers or []),
            ],
        }
    )
    await send({"type": "http.response.body", "body": body})


def _host_name(value: str) -> str | None:
    try:
        parsed = urlsplit("//" + value)
        if parsed.username is not None or parsed.password is not None:
            return None
        _ = parsed.port
        return parsed.hostname
    except ValueError:
        return None


def _is_literal_loopback_request(client: Any, host: str) -> bool:
    if not client or host not in {"127.0.0.1", "::1"}:
        return False
    try:
        return ipaddress.ip_address(client[0]).is_loopback
    except (ValueError, TypeError):
        return False
