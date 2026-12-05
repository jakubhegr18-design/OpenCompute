"""Worker Agent lifecycle: enroll once, then send heartbeats.

The agent detects hardware once, registers with the Coordinator and keeps the
registration alive with heartbeats. Each heartbeat carries a live resource
sample so the Coordinator can see current CPU, RAM and GPU usage. The agent
does not execute tasks or run inference.

Failure policy: enrollment is never replayed automatically because its outcome
may be uncertain. Heartbeat authentication failures stop for administrator
recovery; rate limits and transient errors use bounded backoff.
"""

from __future__ import annotations

import logging
import random
import threading
from collections.abc import Callable
from getpass import getpass

from ..coordinator.models import WorkerMetrics, WorkerRegistration
from ..hardware import detect_hardware
from ..hardware.models import HardwareInfo
from .client import (
    CoordinatorClient,
    CoordinatorError,
    CoordinatorResponseError,
)
from .config import AgentSettings
from .credential_store import (
    CredentialFileError,
    WorkerCredentialStore,
    default_credential_path,
)
from .mapping import HardwareRegistrationError, build_registration
from .monitoring import ResourceSampler
from .offline_buffer import (
    OfflineBufferError,
    OfflineMetricBuffer,
    default_buffer_path,
)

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
        credential_store: WorkerCredentialStore | None = None,
        offline_buffer: OfflineMetricBuffer | None = None,
        enrollment_token_provider: Callable[[], str] = lambda: getpass(
            "One-time OpenCompute enrollment token: "
        ),
    ) -> None:
        self._client = client
        self._settings = settings
        self._detector = detector
        self._sampler = sampler
        self._credential_store = credential_store or WorkerCredentialStore(
            settings.credential_path or default_credential_path(settings.worker_id)
        )
        self._offline_buffer = offline_buffer or OfflineMetricBuffer(
            settings.offline_buffer_path or default_buffer_path(settings.worker_id),
            max_samples=settings.offline_buffer_max_samples,
        )
        self._enrollment_token_provider = enrollment_token_provider

    def run(
        self,
        stop_event: threading.Event | None = None,
        *,
        register_only: bool = False,
    ) -> bool:
        """Run the agent until ``stop_event`` is set.

        Returns ``False`` for unreadable hardware, an enrollment failure or a
        permanent Coordinator rejection. A shutdown request is a clean exit.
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
            "Starting worker '%s' with the Coordinator at %s",
            registration.worker_id,
            self._settings.coordinator_url,
        )
        try:
            credential = self._credential_store.load()
        except CredentialFileError as exc:
            LOGGER.error("Worker credential is unavailable: %s", exc)
            return False

        if credential is None:
            if not self._enroll(registration, stop):
                return stop.is_set()
        else:
            try:
                self._client.set_worker_credential(credential)
            except CoordinatorError as exc:
                LOGGER.error("Worker credential is invalid: %s", exc)
                return False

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

    def _enroll(
        self,
        registration: WorkerRegistration,
        stop: threading.Event,
    ) -> bool:
        """Enroll once, requiring deliberate recovery after an uncertain result."""
        worker_id = registration.worker_id
        if stop.is_set():
            return True
        try:
            enrollment_token = self._enrollment_token_provider().strip()
            worker, credential = self._client.enroll(registration, enrollment_token)
            self._credential_store.save(credential)
            self._client.set_worker_credential(credential)
        except CoordinatorResponseError as exc:
            LOGGER.error(
                "Enrollment for worker '%s' failed with HTTP %s; "
                "obtain a new token or ask the administrator to recover enrollment",
                worker_id,
                exc.status_code,
            )
            return False
        except (CoordinatorError, CredentialFileError, EOFError, OSError) as exc:
            LOGGER.error(
                "Enrollment for worker '%s' did not complete safely; an administrator "
                "may need to revoke the credential and issue a new token (%s)",
                worker_id,
                exc,
            )
            return False
        except Exception:
            LOGGER.exception("Enrollment for worker '%s' failed", worker_id)
            return False
        LOGGER.info("Enrolled worker '%s'", worker.worker_id)
        return True

    def _heartbeat_loop(
        self,
        registration: WorkerRegistration,
        stop: threading.Event,
        sampler: Callable[[], WorkerMetrics] | None,
    ) -> bool:
        """Send authenticated heartbeats until stopped or recovery is needed.

        Returns ``False`` if the Coordinator permanently rejects a heartbeat,
        otherwise ``True`` when the loop ends because of shutdown.
        """
        worker_id = registration.worker_id
        interval = self._settings.heartbeat_interval_seconds
        LOGGER.info("Sending heartbeats every %ss", interval)
        retry_delay = interval
        consecutive_failures = 0
        try:
            buffered_samples = self._offline_buffer.load()
        except OfflineBufferError as exc:
            LOGGER.error("Offline metric buffer is unavailable: %s", exc)
            return False

        while not stop.wait(retry_delay):
            sample = self._sample(sampler)
            try:
                worker = self._client.heartbeat(worker_id, sample)
                if buffered_samples:
                    buffered_samples.clear()
                    self._offline_buffer.save(buffered_samples)
                consecutive_failures = 0
                retry_delay = interval
                LOGGER.debug(
                    "Heartbeat accepted (status=%s, accepting_tasks=%s)",
                    worker.status.value,
                    worker.accepting_tasks,
                )
            except CoordinatorResponseError as exc:
                if exc.status_code in {401, 404}:
                    LOGGER.error(
                        "Coordinator rejected worker '%s' (HTTP %s); stop and "
                        "request administrator recovery or deliberate re-enrollment",
                        worker_id,
                        exc.status_code,
                    )
                    return False
                if 400 <= exc.status_code < 500:
                    if exc.status_code == 429:
                        if exc.retry_after_seconds is not None:
                            retry_delay = exc.retry_after_seconds
                            if retry_delay > self._settings.max_retry_delay_seconds:
                                LOGGER.error(
                                    "Coordinator rate limit for '%s' exceeds the configured "
                                    "maximum wait; stopping",
                                    worker_id,
                                )
                                return False
                        else:
                            retry_delay = self._next_retry_delay(consecutive_failures)
                        consecutive_failures += 1
                        if consecutive_failures > self._settings.max_retry_attempts:
                            LOGGER.error(
                                "Heartbeat retry limit reached for '%s'", worker_id
                            )
                            return False
                        LOGGER.warning(
                            "Heartbeat rate limited for '%s'; retrying after %.1f seconds",
                            worker_id,
                            retry_delay,
                        )
                        continue
                    LOGGER.error(
                        "Coordinator rejected the heartbeat for '%s': %s; stopping",
                        worker_id,
                        exc,
                    )
                    return False
                if sample is not None:
                    buffered_samples.append(sample)
                    try:
                        self._offline_buffer.save(buffered_samples)
                    except OfflineBufferError as buffer_exc:
                        LOGGER.error("Could not buffer offline metrics: %s", buffer_exc)
                        return False
                if self._settings.offline_mode:
                    consecutive_failures = 0
                    retry_delay = self._next_retry_delay(0)
                    LOGGER.warning(
                        "Coordinator unavailable for '%s'; continuing in offline mode",
                        worker_id,
                    )
                    continue
                consecutive_failures += 1
                if consecutive_failures > self._settings.max_retry_attempts:
                    LOGGER.error("Heartbeat retry limit reached for '%s'", worker_id)
                    return False
                retry_delay = self._next_retry_delay(consecutive_failures - 1)
                LOGGER.warning(
                    "Heartbeat for '%s' failed: %s; will retry",
                    worker_id,
                    exc,
                )
            except CoordinatorError as exc:
                if sample is not None:
                    buffered_samples.append(sample)
                    try:
                        self._offline_buffer.save(buffered_samples)
                    except OfflineBufferError as buffer_exc:
                        LOGGER.error("Could not buffer offline metrics: %s", buffer_exc)
                        return False
                if self._settings.offline_mode:
                    consecutive_failures = 0
                    retry_delay = self._next_retry_delay(0)
                    LOGGER.warning(
                        "Coordinator unavailable for '%s'; continuing in offline mode",
                        worker_id,
                    )
                    continue
                consecutive_failures += 1
                if consecutive_failures > self._settings.max_retry_attempts:
                    LOGGER.error("Heartbeat retry limit reached for '%s'", worker_id)
                    return False
                retry_delay = self._next_retry_delay(consecutive_failures - 1)
                LOGGER.warning(
                    "Heartbeat for '%s' failed: %s; will retry",
                    worker_id,
                    exc,
                )

        LOGGER.info("Worker agent stopped")
        return True

    def _next_retry_delay(self, failure_index: int) -> float:
        """Return capped exponential backoff with 50% jitter."""
        base = min(
            self._settings.retry_interval_seconds * (2**failure_index),
            self._settings.max_retry_delay_seconds,
        )
        return min(
            self._settings.max_retry_delay_seconds,
            random.uniform(base * 0.5, base * 1.5),
        )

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
