"""Worker Agent lifecycle: register once, then send heartbeats.

The agent detects hardware once, registers with the Coordinator and keeps the
registration alive with heartbeats. Each heartbeat carries a live resource
sample so the Coordinator can see current CPU, RAM and GPU usage. The agent
does not execute tasks or run inference.

Failure policy:

- Registration 409 Conflict stops the agent. The ID belongs to another worker,
  and heartbeating it would make that worker look alive under an identity this
  agent does not own.
- Registration 4xx errors are permanent and stop the agent.
- Network errors and 5xx responses are retried.
- A heartbeat 404 means the Coordinator lost its in-memory state; the agent
  re-registers immediately.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable

from ..coordinator.models import WorkerMetrics, WorkerRegistration
from ..hardware import detect_hardware
from ..hardware.models import HardwareInfo
from .client import (
    CoordinatorClient,
    CoordinatorError,
    CoordinatorResponseError,
)
from .config import AgentSettings
from .mapping import HardwareRegistrationError, build_registration
from .monitoring import ResourceSampler

LOGGER = logging.getLogger(__name__)


class WorkerAgent:
    """Register this computer and keep it online with heartbeats."""

    def __init__(
        self,
        client: CoordinatorClient,
        settings: AgentSettings,
        *,
        detector: Callable[[], HardwareInfo] = detect_hardware,
        sampler: Callable[[], WorkerMetrics] | None = None,
    ) -> None:
        self._client = client
        self._settings = settings
        self._detector = detector
        self._sampler = sampler

    def run(
        self,
        stop_event: threading.Event | None = None,
        *,
        register_only: bool = False,
    ) -> bool:
        """Run the agent until ``stop_event`` is set.

        Returns ``False`` only for unreadable hardware or a permanent
        Coordinator rejection. A shutdown request (including Ctrl+C during
        registration retries) is treated as a clean exit and returns ``True``.
        """
        stop = stop_event or threading.Event()

        try:
            hardware = self._detector()
        except Exception:
            LOGGER.exception("Hardware detection failed; the agent cannot start")
            return False

        try:
            registration = build_registration(hardware, self._settings)
        except HardwareRegistrationError as exc:
            LOGGER.error("Worker agent cannot start: %s", exc)
            return False

        LOGGER.info(
            "Registering worker '%s' with the Coordinator at %s",
            registration.worker_id,
            self._settings.coordinator_url,
        )
        if not self._ensure_registered(registration, stop):
            # A stop request during retries is a clean shutdown, not a failure.
            return stop.is_set()

        if register_only:
            LOGGER.info("Registration complete; exiting because --once was used")
            return True

        sampler = self._make_sampler()
        return self._heartbeat_loop(registration, stop, sampler)

    def _make_sampler(self) -> Callable[[], WorkerMetrics] | None:
        """Return a sampler, or ``None`` when monitoring is disabled."""
        if not self._settings.monitor_enabled:
            LOGGER.info("Resource monitoring is disabled")
            return None
        if self._sampler is not None:
            return self._sampler
        return ResourceSampler().sample

    def _ensure_registered(
        self,
        registration: WorkerRegistration,
        stop: threading.Event,
    ) -> bool:
        """Register, retrying transient failures until success or shutdown."""
        worker_id = registration.worker_id

        while not stop.is_set():
            try:
                worker = self._client.register(registration)
            except CoordinatorResponseError as exc:
                if exc.status_code == 409:
                    LOGGER.error(
                        "Worker ID '%s' is already registered with the "
                        "Coordinator. Refusing to take over another worker's ID, "
                        "and no heartbeats will be sent. Stop the other agent "
                        "using this ID or choose a different --worker-id.",
                        worker_id,
                    )
                    return False
                if 400 <= exc.status_code < 500:
                    LOGGER.error(
                        "Coordinator rejected worker '%s': %s",
                        worker_id,
                        exc,
                    )
                    return False
                LOGGER.warning(
                    "Coordinator could not register worker '%s': %s; retrying in %ss",
                    worker_id,
                    exc,
                    self._settings.retry_interval_seconds,
                )
            except CoordinatorError as exc:
                LOGGER.warning(
                    "Could not register worker '%s': %s; retrying in %ss",
                    worker_id,
                    exc,
                    self._settings.retry_interval_seconds,
                )
            else:
                LOGGER.info(
                    "Registered worker '%s' (status=%s)",
                    worker.worker_id,
                    worker.status.value,
                )
                return True

            if stop.wait(self._settings.retry_interval_seconds):
                return False

        return False

    def _heartbeat_loop(
        self,
        registration: WorkerRegistration,
        stop: threading.Event,
        sampler: Callable[[], WorkerMetrics] | None,
    ) -> bool:
        """Send heartbeats until stopped, re-registering after a 404.

        Returns ``False`` if the Coordinator permanently rejects a heartbeat,
        otherwise ``True`` when the loop ends because of shutdown.
        """
        worker_id = registration.worker_id
        interval = self._settings.heartbeat_interval_seconds
        LOGGER.info("Sending heartbeats every %ss", interval)

        while not stop.wait(interval):
            try:
                worker = self._client.heartbeat(worker_id, self._sample(sampler))
                LOGGER.debug(
                    "Heartbeat accepted (status=%s, accepting_tasks=%s)",
                    worker.status.value,
                    worker.accepting_tasks,
                )
            except CoordinatorResponseError as exc:
                if exc.status_code == 404:
                    LOGGER.warning(
                        "Coordinator no longer knows worker '%s'; re-registering",
                        worker_id,
                    )
                    if not self._ensure_registered(registration, stop):
                        return False
                    continue
                if 400 <= exc.status_code < 500:
                    LOGGER.error(
                        "Coordinator rejected the heartbeat for '%s': %s; stopping",
                        worker_id,
                        exc,
                    )
                    return False
                LOGGER.warning(
                    "Heartbeat for '%s' failed: %s; will retry",
                    worker_id,
                    exc,
                )
            except CoordinatorError as exc:
                LOGGER.warning(
                    "Heartbeat for '%s' failed: %s; will retry",
                    worker_id,
                    exc,
                )

        LOGGER.info("Worker agent stopped")
        return True

    @staticmethod
    def _sample(
        sampler: Callable[[], WorkerMetrics] | None,
    ) -> WorkerMetrics | None:
        """Take one sample, tolerating a sampler failure."""
        if sampler is None:
            return None
        try:
            return sampler()
        except Exception:
            LOGGER.warning(
                "Resource sampling failed; sending a heartbeat without metrics",
                exc_info=True,
            )
            return None
