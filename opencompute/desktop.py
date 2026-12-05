"""Launch the local Coordinator and browser dashboard."""

from __future__ import annotations

import argparse
import threading
import time
import webbrowser

import uvicorn


def main() -> int:
    parser = argparse.ArgumentParser(prog="OpenCompute")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument(
        "--no-browser",
        action="store_true",
        help="Do not open the dashboard automatically",
    )
    args = parser.parse_args()
    if args.host not in {"127.0.0.1", "::1"}:
        parser.error("The desktop launcher only permits literal loopback hosts")
    if not args.no_browser:
        threading.Thread(
            target=_open_browser,
            args=(f"http://{args.host}:{args.port}/dashboard",),
            daemon=True,
        ).start()
    uvicorn.run(
        "opencompute.coordinator.main:app",
        host=args.host,
        port=args.port,
        reload=False,
        log_level="info",
    )
    return 0


def _open_browser(url: str) -> None:
    time.sleep(0.8)
    webbrowser.open(url)


if __name__ == "__main__":
    raise SystemExit(main())
