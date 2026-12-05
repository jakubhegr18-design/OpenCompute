"""Background monitoring that marks unresponsive workers offline.

One monitor instance and one asyncio task exist per Coordinator application.
The task sweeps the store on a fixed interval; it does not create a timer per
worker, which keeps the design workable for larger worker counts.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging

from .models import Worker
from .registry import WorkerRegistry

LOGGER = logging.getLogger(__name__)


class OfflineMonitor:
    """Periodically marks workers whose last heartbeat is too old as offline."""

    def __init__(
        self,
        registry: WorkerRegistry,
        *,
        interval_seconds: float,
    ) -> None:
        if interval_seconds <= 0:
            raise ValueError("interval_seconds must be greater than zero")
        self._registry = registry
        self._interval_seconds = interval_seconds
        self._task: asyncio.Task[None] | None = None

    @property
    def is_running(self) -> bool:
        """Return whether the background task is currently active."""
        return self._task is not None and not self._task.done()

    def start(self) -> asyncio.Task[None]:
        """Start the monitor once and return its task.

        Calling ``start`` again while the task is running returns the existing
        task instead of creating a duplicate monitor.
        """
        if self._task is not None and not self._task.done():
            return self._task

        self._task = asyncio.create_task(
            self._run(),
            name="opencompute-offline-monitor",
        )
        return self._task

    async def stop(self) -> None:
        """Cancel the monitor task and wait for it to finish.

        Safe to call multiple times and safe when the monitor was never started.
        """
        task = self._task
        self._task = None
        if task is None:
            return

        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task

    def sweep_once(self) -> list[Worker]:
        """Run one offline-detection pass.

        Also used directly by tests so timeout behavior can be verified without
        sleeping or waiting for the background loop.
        """
        offline = self._registry.mark_stale_workers_offline()
        if offline:
            LOGGER.info(
                "Marked %d worker(s) offline: %s",
                len(offline),
                ", ".join(worker.worker_id for worker in offline),
            )
        return offline

    async def _run(self) -> None:
        LOGGER.info(
            "Offline monitor started (interval=%ss)",
            self._interval_seconds,
        )
        try:
            while True:
                try:
                    # The SQLite adapter is synchronous; keep database lock
                    # waits off the asyncio event loop.
                    await asyncio.to_thread(self.sweep_once)
                except Exception:
                    # A failed sweep must not kill the monitor permanently.
                    LOGGER.exception("Offline sweep failed; will retry")

                await asyncio.sleep(self._interval_seconds)
        finally:
            LOGGER.info("Offline monitor stopped")
