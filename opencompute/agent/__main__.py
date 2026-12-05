"""Command-line entry point for the Worker Agent.

Usage:
    python -m opencompute.agent
    python -m opencompute.agent --once
"""

from __future__ import annotations

import argparse
import logging
import signal
import threading
from collections.abc import Sequence

from pydantic import ValidationError
from pydantic_settings import SettingsError

from .. import __version__
from .client import CoordinatorClient
from .config import AgentSettings
from .runner import WorkerAgent

LOGGER = logging.getLogger(__name__)


def _parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="python -m opencompute.agent",
        description=(
            "Detect local hardware, register with the OpenCompute Coordinator, "
            "send live resource samples and keep the worker online with "
            "heartbeats."
        ),
    )
    parser.add_argument(
        "--coordinator-url",
        help="Coordinator base URL (default: http://127.0.0.1:8000)",
    )
    parser.add_argument(
        "--ca-bundle",
        help="Private CA bundle for verifying an HTTPS Coordinator",
    )
    parser.add_argument(
        "--credential-file",
        help="Worker credential path (default: private per-user state directory)",
    )
    parser.add_argument("--worker-id", help="Unique worker ID")
    parser.add_argument("--display-name", help="Human-readable worker name")
    parser.add_argument(
        "--simulated",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="Mark this as a simulated worker (--no-simulated for a real PC)",
    )
    parser.add_argument(
        "--heartbeat-interval",
        type=float,
        help="Seconds between heartbeats (default: 5)",
    )
    parser.add_argument(
        "--monitor",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="Sample live CPU/RAM/GPU usage (--no-monitor to disable)",
    )
    parser.add_argument(
        "--max-cpu-percent",
        type=float,
        help="CPU threshold for accepting tasks (default: 90)",
    )
    parser.add_argument(
        "--max-memory-percent",
        type=float,
        help="RAM threshold for accepting tasks (default: 90)",
    )
    parser.add_argument(
        "--max-gpu-percent",
        type=float,
        help="GPU threshold for accepting tasks (default: 90)",
    )
    parser.add_argument(
        "--max-vram-percent",
        type=float,
        help="VRAM threshold for accepting tasks (default: 90)",
    )
    parser.add_argument(
        "--log-level",
        default="INFO",
        choices=["DEBUG", "INFO", "WARNING", "ERROR"],
        help="Logging verbosity (default: INFO)",
    )
    parser.add_argument(
        "--once",
        action="store_true",
        help="Register once and exit instead of sending heartbeats",
    )
    return parser.parse_args(argv)


def _build_settings(args: argparse.Namespace) -> AgentSettings:
    overrides: dict[str, object] = {}
    if args.coordinator_url is not None:
        overrides["coordinator_url"] = args.coordinator_url
    if args.ca_bundle is not None:
        overrides["ca_bundle"] = args.ca_bundle
    if args.credential_file is not None:
        overrides["credential_path"] = args.credential_file
    if args.worker_id is not None:
        overrides["worker_id"] = args.worker_id
    if args.display_name is not None:
        overrides["display_name"] = args.display_name
    if args.simulated is not None:
        overrides["simulated"] = args.simulated
    if args.heartbeat_interval is not None:
        overrides["heartbeat_interval_seconds"] = args.heartbeat_interval
    if args.monitor is not None:
        overrides["monitor_enabled"] = args.monitor
    if args.max_cpu_percent is not None:
        overrides["max_cpu_percent"] = args.max_cpu_percent
    if args.max_memory_percent is not None:
        overrides["max_memory_percent"] = args.max_memory_percent
    if args.max_gpu_percent is not None:
        overrides["max_gpu_percent"] = args.max_gpu_percent
    if args.max_vram_percent is not None:
        overrides["max_vram_percent"] = args.max_vram_percent
    return AgentSettings(**overrides)


def _install_signal_handlers(stop_event: threading.Event) -> None:
    def handle_signal(signum: int, _frame: object) -> None:
        LOGGER.info("Received %s; shutting down", signal.Signals(signum).name)
        stop_event.set()

    for signal_number in (signal.SIGINT, signal.SIGTERM):
        try:
            signal.signal(signal_number, handle_signal)
        except (ValueError, OSError):
            # Signal handlers can only be installed in the main thread, and not
            # every platform exposes every signal. The stop event still works.
            LOGGER.debug("Could not install a handler for %s", signal_number)


def main(argv: Sequence[str] | None = None) -> int:
    args = _parse_args(argv)
    logging.basicConfig(
        level=getattr(logging, args.log_level),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    # httpx logs every request at INFO; the agent's own logs are more useful.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)

    try:
        settings = _build_settings(args)
    except (ValidationError, SettingsError) as exc:
        LOGGER.error("Invalid configuration: %s", exc)
        return 2

    stop_event = threading.Event()
    _install_signal_handlers(stop_event)

    LOGGER.info(
        "OpenCompute worker agent %s starting (Coordinator: %s)",
        __version__,
        settings.coordinator_url,
    )

    try:
        with CoordinatorClient(
            settings.coordinator_url,
            timeout_seconds=settings.request_timeout_seconds,
            ca_bundle=settings.ca_bundle,
        ) as client:
            agent = WorkerAgent(client, settings)
            success = agent.run(stop_event, register_only=args.once)
    except KeyboardInterrupt:
        LOGGER.info("Interrupted; shutting down")
        return 0

    return 0 if success else 1


if __name__ == "__main__":
    raise SystemExit(main())
