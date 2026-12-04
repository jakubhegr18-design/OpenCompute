"""OpenCompute Coordinator application factory.

Run locally with:
    uvicorn opencompute.coordinator.main:app --reload

Interactive API documentation is then available at http://127.0.0.1:8000/docs
"""

from __future__ import annotations

from fastapi import FastAPI

from .. import __version__
from . import api
from .registry import WorkerRegistry
from .store import InMemoryWorkerStore, WorkerStore

DESCRIPTION = """
The OpenCompute Coordinator tracks worker hardware and availability so that AI
work can later be routed to suitable machines.

**Current scope (Phase 2, part 1):** worker registration and inspection.
Heartbeats, offline detection, routing and authentication are not implemented
yet.

Workers carry a `simulated` flag so virtual workers on the development machine
are clearly distinguishable from real computers.
""".strip()


def create_app(*, store: WorkerStore | None = None) -> FastAPI:
    """Create the Coordinator application.

    ``store`` is injectable so tests (and a future database adapter) can supply
    their own persistence implementation.
    """
    app = FastAPI(
        title="OpenCompute Coordinator",
        version=__version__,
        description=DESCRIPTION,
        openapi_tags=[
            {
                "name": "workers",
                "description": "Register and inspect compute workers.",
            },
            {
                "name": "system",
                "description": "Coordinator health and metadata.",
            },
        ],
    )

    app.state.registry = WorkerRegistry(store or InMemoryWorkerStore())
    app.include_router(api.router)

    @app.get("/health", tags=["system"], summary="Coordinator health check")
    def health() -> dict[str, str]:
        """Report that the Coordinator process is running."""
        return {"status": "ok"}

    return app


app = create_app()
