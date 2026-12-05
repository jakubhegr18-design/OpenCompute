"""OpenCompute Coordinator application factory.

Run locally with:
    uvicorn opencompute.coordinator.main:app --reload

API documentation is disabled by default. Local development may explicitly
enable it with OPENCOMPUTE_DEVELOPMENT_DOCS=true.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import timedelta

from fastapi import FastAPI
from fastapi.responses import HTMLResponse

from .. import __version__
from . import api
from .clock import Clock
from .config import Settings
from .dashboard import dashboard_response
from .monitor import OfflineMonitor
from .registry import WorkerRegistry
from .request_security import CoordinatorRequestGuard, SlidingWindowLimiter
from .sqlite_store import SQLiteWorkerStore
from .store import WorkerStore

DESCRIPTION = """
The OpenCompute Coordinator tracks worker hardware and availability so that AI
work can later be routed to suitable machines.

**Current scope:** persistent worker registration and advisory routing,
authenticated enrollment and heartbeats, and online/offline detection. Task
assignment and inference are not implemented.

Workers carry a `simulated` flag so virtual workers on the development machine
are clearly distinguishable from real computers.

A background monitor marks workers offline when they stop sending heartbeats.
The timeout and sweep interval are configurable with
`OPENCOMPUTE_HEARTBEAT_TIMEOUT_SECONDS` and
`OPENCOMPUTE_MONITOR_INTERVAL_SECONDS`.
""".strip()


def create_app(
    *,
    store: WorkerStore | None = None,
    settings: Settings | None = None,
    clock: Clock | None = None,
) -> FastAPI:
    """Create the Coordinator application.

    ``store``, ``settings`` and ``clock`` are injectable so tests (and a future
    database adapter) can supply their own implementations.
    """
    resolved_settings = settings or Settings()
    resolved_store = (
        store
        if store is not None
        else SQLiteWorkerStore(
            resolved_settings.database_path,
            busy_timeout_seconds=resolved_settings.database_busy_timeout_seconds,
        )
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        monitor: OfflineMonitor = app.state.monitor
        try:
            initialize = getattr(resolved_store, "initialize", None)
            if initialize is not None:
                initialize()
            if resolved_settings.monitor_enabled:
                monitor.start()
            yield
        finally:
            # Always stop the task, including on startup failures or reload.
            try:
                await monitor.stop()
            finally:
                close = getattr(resolved_store, "close", None)
                if close is not None:
                    close()

    app = FastAPI(
        title="OpenCompute Coordinator",
        version=__version__,
        description=DESCRIPTION,
        lifespan=lifespan,
        docs_url="/docs" if resolved_settings.development_docs else None,
        redoc_url="/redoc" if resolved_settings.development_docs else None,
        openapi_url="/openapi.json" if resolved_settings.development_docs else None,
        openapi_tags=[
            {
                "name": "workers",
                "description": ("Register, inspect and heartbeat compute workers."),
            },
            {
                "name": "system",
                "description": "Coordinator health and metadata.",
            },
        ],
    )
    app.add_middleware(
        CoordinatorRequestGuard,
        allowed_hosts=resolved_settings.allowed_hosts,
        max_body_bytes=resolved_settings.max_request_body_bytes,
    )

    registry = WorkerRegistry(
        resolved_store,
        clock=clock,
        heartbeat_timeout=timedelta(
            seconds=resolved_settings.heartbeat_timeout_seconds
        ),
    )

    app.state.settings = resolved_settings
    app.state.rate_limiter = SlidingWindowLimiter()
    app.state.store = resolved_store
    app.state.registry = registry
    app.state.monitor = OfflineMonitor(
        registry,
        interval_seconds=resolved_settings.monitor_interval_seconds,
    )
    app.include_router(api.router)
    app.include_router(api.admin_router)

    @app.get("/health", tags=["system"], summary="Coordinator health check")
    def health() -> dict[str, str]:
        """Report that the Coordinator process is running."""
        return {"status": "ok"}

    @app.get(
        "/dashboard",
        response_class=HTMLResponse,
        include_in_schema=False,
        tags=["system"],
    )
    def dashboard() -> HTMLResponse:
        """Serve the browser dashboard shell; data still requires admin auth."""
        return dashboard_response()

    return app


app = create_app()
