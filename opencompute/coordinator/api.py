"""HTTP routes for worker registration and inspection."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status

from .models import Worker, WorkerRegistration
from .registry import WorkerRegistry
from .store import DuplicateWorkerError

router = APIRouter(prefix="/api/v1/workers", tags=["workers"])


def get_registry(request: Request) -> WorkerRegistry:
    """Return the registry attached to the running application."""
    return request.app.state.registry


@router.post(
    "",
    response_model=Worker,
    status_code=status.HTTP_201_CREATED,
    summary="Register a worker",
    responses={
        status.HTTP_409_CONFLICT: {
            "description": "A worker with this ID is already registered"
        }
    },
)
def register_worker(
    registration: WorkerRegistration,
    response: Response,
    registry: WorkerRegistry = Depends(get_registry),
) -> Worker:
    """Register a new worker.

    Worker IDs must be unique. Registering an ID that already exists returns
    ``409 Conflict`` instead of silently overwriting the existing worker.
    Registration does not imply a heartbeat: liveness tracking is added in
    Phase 2, part 2.
    """
    try:
        worker = registry.register(registration)
    except DuplicateWorkerError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc

    response.headers["Location"] = f"{router.prefix}/{worker.worker_id}"
    return worker


@router.get(
    "",
    response_model=list[Worker],
    summary="List workers",
)
def list_workers(
    registry: WorkerRegistry = Depends(get_registry),
) -> list[Worker]:
    """Return all registered workers in registration order.

    Both real and simulated workers are returned; use the ``simulated`` field
    to tell them apart.
    """
    return registry.list_workers()


@router.get(
    "/{worker_id}",
    response_model=Worker,
    summary="Get a worker",
    responses={status.HTTP_404_NOT_FOUND: {"description": "Worker not found"}},
)
def get_worker(
    worker_id: str,
    registry: WorkerRegistry = Depends(get_registry),
) -> Worker:
    """Return a single worker by its ID."""
    worker = registry.get(worker_id)
    if worker is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Worker '{worker_id}' not found",
        )
    return worker
