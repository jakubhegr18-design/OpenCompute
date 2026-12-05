"""HTTP client for the Coordinator worker API.

The client wraps the two endpoints the Worker Agent needs: one-time enrollment
and heartbeat. It converts transport failures and non-2xx responses into typed
exceptions so the agent can apply deliberate recovery and bounded retry policy.
"""

from __future__ import annotations

from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path

import httpx
from pydantic import ValidationError

from ..coordinator.security import TokenType, parse_bearer_header
from ..coordinator.models import Worker, WorkerMetrics, WorkerRegistration
from .config import validate_coordinator_url

WORKERS_PATH = "/api/v1/workers"


class CoordinatorError(Exception):
    """Base error for Coordinator communication."""


class CoordinatorUnavailableError(CoordinatorError):
    """The Coordinator could not be reached or did not answer in time."""


class CoordinatorResponseError(CoordinatorError):
    """The Coordinator answered with an error status."""

    def __init__(
        self,
        status_code: int,
        detail: str,
        *,
        retry_after_seconds: float | None = None,
    ) -> None:
        self.status_code = status_code
        self.detail = detail
        self.retry_after_seconds = retry_after_seconds
        super().__init__(f"Coordinator returned HTTP {status_code}: {detail}")


class CoordinatorProtocolError(CoordinatorError):
    """The Coordinator answered with a body the agent could not understand."""


class CoordinatorClient:
    """Small synchronous client bound to one Coordinator base URL."""

    def __init__(
        self,
        base_url: str,
        *,
        timeout_seconds: float = 5.0,
        ca_bundle: Path | None = None,
        http_client: httpx.Client | None = None,
    ) -> None:
        self._base_url = validate_coordinator_url(base_url)
        self._owns_client = http_client is None
        self._worker_credential: str | None = None
        self._client = http_client or httpx.Client(
            timeout=timeout_seconds,
            verify=str(ca_bundle) if ca_bundle is not None else True,
            trust_env=False,
            follow_redirects=False,
        )

    def enroll(
        self,
        registration: WorkerRegistration,
        enrollment_token: str,
    ) -> tuple[Worker, str]:
        """Enroll with a one-time token and return the new worker credential."""
        parsed = parse_bearer_header(f"Bearer {enrollment_token}")
        if parsed is None or parsed[0] is not TokenType.ENROLLMENT:
            raise CoordinatorProtocolError("Enrollment token is malformed")
        response = self._post(
            f"{self._base_url}{WORKERS_PATH}",
            json=registration.model_dump(mode="json"),
            headers={"Authorization": f"Bearer {enrollment_token}"},
        )
        try:
            payload = response.json()
            credential = payload.pop("worker_credential")
            worker = Worker.model_validate(payload)
        except (ValueError, ValidationError, AttributeError, KeyError) as exc:
            raise CoordinatorProtocolError(
                "Coordinator returned an unexpected enrollment payload"
            ) from exc
        parsed_credential = parse_bearer_header(f"Bearer {credential}")
        if parsed_credential is None or parsed_credential[0] is not TokenType.WORKER:
            raise CoordinatorProtocolError(
                "Coordinator returned an invalid worker credential"
            )
        return worker, credential

    def set_worker_credential(self, credential: str) -> None:
        """Attach the credential to future worker API requests."""
        parsed = parse_bearer_header(f"Bearer {credential}")
        if parsed is None or parsed[0] is not TokenType.WORKER:
            raise CoordinatorProtocolError("Worker credential is malformed")
        self._worker_credential = credential

    def heartbeat(
        self,
        worker_id: str,
        metrics: WorkerMetrics | None = None,
    ) -> Worker:
        """Send one heartbeat, or raise a typed Coordinator error.

        When ``metrics`` is provided it is sent as the optional heartbeat body.
        Without it the request has no body, which keeps older heartbeats valid.
        """
        body = (
            {"metrics": metrics.model_dump(mode="json")}
            if metrics is not None
            else None
        )
        return self._parse_worker(
            self._post(
                f"{self._base_url}{WORKERS_PATH}/{worker_id}/heartbeat",
                json=body,
            )
        )

    def close(self) -> None:
        """Close the underlying HTTP client if this object created it."""
        if self._owns_client:
            self._client.close()

    def __enter__(self) -> CoordinatorClient:
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    def _post(self, url: str, **kwargs: object) -> httpx.Response:
        headers = dict(kwargs.pop("headers", {}) or {})
        if self._worker_credential is not None:
            headers.setdefault("Authorization", f"Bearer {self._worker_credential}")
        if headers:
            kwargs["headers"] = headers
        try:
            response = self._client.post(url, **kwargs)  # type: ignore[arg-type]
        except httpx.HTTPError as exc:
            raise CoordinatorUnavailableError(
                f"Could not reach the Coordinator at {self._base_url}: {exc}"
            ) from exc

        if response.status_code >= 400:
            raise CoordinatorResponseError(
                response.status_code,
                _extract_detail(response),
                retry_after_seconds=_retry_after_seconds(response),
            )
        return response

    @staticmethod
    def _parse_worker(response: httpx.Response) -> Worker:
        try:
            return Worker.model_validate(response.json())
        except (ValueError, ValidationError) as exc:
            raise CoordinatorProtocolError(
                "Coordinator returned an unexpected worker payload"
            ) from exc


def _extract_detail(response: httpx.Response) -> str:
    try:
        payload = response.json()
    except ValueError:
        return response.text.strip()[:200] or "no response body"

    if isinstance(payload, dict) and "detail" in payload:
        return str(payload["detail"])[:200]
    return str(payload)[:200]


def _retry_after_seconds(response: httpx.Response) -> float | None:
    """Parse Retry-After as delta seconds or an HTTP date."""
    value = response.headers.get("Retry-After")
    if value is None:
        return None
    try:
        seconds = float(value)
    except ValueError:
        try:
            target = parsedate_to_datetime(value)
        except (TypeError, ValueError, OverflowError):
            return None
        if target.tzinfo is None:
            return None
        seconds = (
            target.astimezone(timezone.utc) - datetime.now(timezone.utc)
        ).total_seconds()
    return max(0.0, seconds) if seconds >= 0 else 0.0
