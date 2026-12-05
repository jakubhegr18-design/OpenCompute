"""HTTP client for the Coordinator worker API.

The client wraps the two endpoints the Worker Agent needs: registration and
heartbeat. It converts transport failures and non-2xx responses into typed
exceptions so the agent loop can decide whether to retry, re-register or stop.
"""

from __future__ import annotations

import httpx
from pydantic import ValidationError

from ..coordinator.models import Worker, WorkerMetrics, WorkerRegistration

WORKERS_PATH = "/api/v1/workers"


class CoordinatorError(Exception):
    """Base error for Coordinator communication."""


class CoordinatorUnavailableError(CoordinatorError):
    """The Coordinator could not be reached or did not answer in time."""


class CoordinatorResponseError(CoordinatorError):
    """The Coordinator answered with an error status."""

    def __init__(self, status_code: int, detail: str) -> None:
        self.status_code = status_code
        self.detail = detail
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
        http_client: httpx.Client | None = None,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._owns_client = http_client is None
        self._client = http_client or httpx.Client(timeout=timeout_seconds)

    def register(self, registration: WorkerRegistration) -> Worker:
        """Register the worker, or raise a typed Coordinator error."""
        return self._parse_worker(
            self._post(
                f"{self._base_url}{WORKERS_PATH}",
                json=registration.model_dump(mode="json"),
            )
        )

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
