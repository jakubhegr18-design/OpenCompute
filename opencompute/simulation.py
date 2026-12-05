"""Run several simulated Worker Agents against one local Coordinator.

This is a development helper. Every simulated worker still uses the normal
Agent HTTP contract and reports the host's detected hardware; it does not
create virtual CPUs, GPUs, or separate resource capacity.
"""

from __future__ import annotations

import argparse
import getpass
import logging
import os
import signal
import threading
from collections.abc import Callable, Sequence

from pydantic import ValidationError
from pydantic_settings import SettingsError

from . import __version__
from .agent.client import CoordinatorClient
from .agent.config import AgentSettings
from .agent.credential_store import (
    CredentialFileError,
    WorkerCredentialStore,
    default_credential_path,
)
from .agent.runner import WorkerAgent

LOGGER = logging.getLogger(__name__)
MAX_SIMULATED_WORKERS = 32


def build_worker_settings(
    *,
    count: int,
    worker_id_prefix: str,
    display_name_prefix: str,
    coordinator_url: str,
    heartbeat_interval_seconds: float,
    monitor_enabled: bool = False,
) -> list[AgentSettings]:
    """Validate the full simulation configuration before starting workers."""
    if not 1 <= count <= MAX_SIMULATED_WORKERS:
        raise ValueError(f"workers must be between 1 and {MAX_SIMULATED_WORKERS}")

    settings = [
        AgentSettings(
            coordinator_url=coordinator_url,
            worker_id=f"{worker_id_prefix}-{index:02d}",
            display_name=f"{display_name_prefix} {index:02d}",
            simulated=True,
            tags=["simulation"],
            heartbeat_interval_seconds=heartbeat_interval_seconds,
            monitor_enabled=monitor_enabled,
        )
        for index in range(1, count + 1)
    ]
    worker_ids = [worker.worker_id for worker in settings]
    if len(set(worker_ids)) != len(worker_ids):
        raise ValueError("simulated worker IDs must be unique")
    return settings


def _run_worker(
    settings: AgentSettings,
    stop: threading.Event,
    enrollment_token_provider: Callable[[], str] | None = None,
) -> bool:
    """Run one worker and close its HTTP client when it exits."""
    try:
        with CoordinatorClient(
            settings.coordinator_url,
            timeout_seconds=settings.request_timeout_seconds,
            ca_bundle=settings.ca_bundle,
        ) as client:
            return WorkerAgent(
                client,
                settings,
                enrollment_token_provider=enrollment_token_provider
                or (
                    lambda: getpass.getpass(
                        f"Enrollment token for {settings.worker_id}: "
                    )
                ),
            ).run(stop)
    except Exception:
        LOGGER.exception("Simulated worker '%s' crashed", settings.worker_id)
        return False


def run_simulation(
    workers: Sequence[AgentSettings],
    stop: threading.Event | None = None,
    *,
    enrollment_tokens: dict[str, str] | None = None,
) -> bool:
    """Run all agents concurrently; stop peers if any agent fails."""
    if not workers:
        raise ValueError("at least one simulated worker is required")
    ids = [worker.worker_id for worker in workers]
    if len(set(ids)) != len(ids):
        raise ValueError("simulated worker IDs must be unique")
    if any(not worker.simulated for worker in workers):
        raise ValueError("all simulation workers must be marked simulated")
    if enrollment_tokens is not None and set(enrollment_tokens) - set(ids):
        raise ValueError("enrollment tokens contain an unknown simulated worker ID")

    stop_event = stop or threading.Event()
    failed = threading.Event()

    def run(settings: AgentSettings) -> None:
        if enrollment_tokens is None:
            succeeded = _run_worker(settings, stop_event)
        else:
            token = enrollment_tokens.get(settings.worker_id)
            succeeded = _run_worker(
                settings,
                stop_event,
                (lambda: token) if token is not None else None,
            )
        if not succeeded:
            failed.set()
            stop_event.set()

    threads = [
        threading.Thread(
            target=run,
            args=(settings,),
            name=f"worker-{settings.worker_id}",
        )
        for settings in workers
    ]
    started: list[threading.Thread] = []
    try:
        for thread in threads:
            thread.start()
            started.append(thread)
        while any(thread.is_alive() for thread in started):
            if stop_event.wait(0.1):
                break
    finally:
        stop_event.set()
        for thread in started:
            thread.join()
    return not failed.is_set()


def _parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="python -m opencompute.simulation",
        description="Run multiple simulated OpenCompute Worker Agents locally.",
    )
    parser.add_argument("--workers", type=int, default=3)
    parser.add_argument("--worker-id-prefix", default="pc1-sim")
    parser.add_argument("--display-name-prefix", default="PC1 simulated worker")
    parser.add_argument("--coordinator-url")
    parser.add_argument("--heartbeat-interval", type=float, default=5.0)
    parser.add_argument(
        "--monitor",
        action="store_true",
        help="Sample host resources for each simulated worker (off by default).",
    )
    parser.add_argument(
        "--log-level",
        default="INFO",
        choices=["DEBUG", "INFO", "WARNING", "ERROR"],
    )
    return parser.parse_args(argv)


def _install_signal_handlers(stop: threading.Event) -> None:
    def handle_signal(signum: int, _frame: object) -> None:
        LOGGER.info(
            "Received %s; stopping simulated workers", signal.Signals(signum).name
        )
        stop.set()

    for signum in (signal.SIGINT, signal.SIGTERM):
        try:
            signal.signal(signum, handle_signal)
        except (ValueError, OSError):
            LOGGER.debug("Could not install a handler for %s", signum)


def main(argv: Sequence[str] | None = None) -> int:
    args = _parse_args(argv)
    logging.basicConfig(
        level=getattr(logging, args.log_level),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)

    try:
        workers = build_worker_settings(
            count=args.workers,
            worker_id_prefix=args.worker_id_prefix,
            display_name_prefix=args.display_name_prefix,
            coordinator_url=(
                args.coordinator_url
                if args.coordinator_url is not None
                else os.environ.get(
                    "OPENCOMPUTE_AGENT_COORDINATOR_URL", "http://127.0.0.1:8000"
                )
            ),
            heartbeat_interval_seconds=args.heartbeat_interval,
            monitor_enabled=args.monitor,
        )
    except (ValidationError, SettingsError, ValueError) as exc:
        LOGGER.error("Invalid simulation configuration: %s", exc)
        return 2

    enrollment_tokens: dict[str, str] = {}
    try:
        for worker in workers:
            credential_path = worker.credential_path or default_credential_path(
                worker.worker_id
            )
            saved_credential = WorkerCredentialStore(credential_path).load()
            if saved_credential is None:
                token = getpass.getpass(
                    f"One-time enrollment token for {worker.worker_id}: "
                ).strip()
                if not token:
                    LOGGER.error(
                        "An enrollment token is required for %s", worker.worker_id
                    )
                    return 2
                enrollment_tokens[worker.worker_id] = token
    except (CredentialFileError, EOFError, OSError) as exc:
        LOGGER.error("Could not load simulated worker credentials: %s", exc)
        return 2

    stop = threading.Event()
    _install_signal_handlers(stop)
    LOGGER.info(
        "OpenCompute simulator %s starting %d workers; press Ctrl+C to stop",
        __version__,
        len(workers),
    )
    try:
        success = run_simulation(workers, stop, enrollment_tokens=enrollment_tokens)
    except KeyboardInterrupt:
        stop.set()
        return 0
    return 0 if success else 1


if __name__ == "__main__":
    raise SystemExit(main())
