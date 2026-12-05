"""HTTP routes for worker registration, inspection and heartbeats."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from math import ceil

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status

from .models import (
    Worker,
    WorkerHeartbeat,
    WorkerRegistration,
    RoutingRequirements,
    RoutingResponse,
    AdminCredentialResponse,
    AdminEnrollmentRequest,
    AdminEnrollmentResponse,
    AuditEvent,
    WorkerEnrollmentResponse,
    WorkerStatus,
)
from .registry import WorkerRegistry
from .routing import recommend_workers
from .security import TokenType, create_token, hash_token, parse_bearer_header

router = APIRouter(prefix="/api/v1/workers", tags=["workers"])
admin_router = APIRouter(prefix="/api/v1/admin", tags=["admin"])
_GENERIC_UNAUTHORIZED = "Authentication required"
_ENROLLMENT_LIFETIME = timedelta(minutes=15)


def get_registry(request: Request) -> WorkerRegistry:
    """Return the registry attached to the running application."""
    return request.app.state.registry


def _record_auth_failure(request: Request, reason: str) -> None:
    remote = request.client.host if request.client else "unknown"
    _enforce_limit(
        request,
        "authentication-failure",
        remote,
        limit=10,
        window_seconds=60,
    )
    _enforce_limit(
        request,
        "authentication-failure-hour",
        remote,
        limit=100,
        window_seconds=3600,
    )
    request.app.state.store.append_audit_event(
        datetime.now(timezone.utc),
        "authentication_failed",
        None,
        remote,
        getattr(request.state, "request_id", None),
        reason,
    )


def _enforce_limit(
    request: Request,
    bucket: str,
    key: str,
    *,
    limit: int,
    window_seconds: float,
) -> None:
    retry_after, first_block = request.app.state.rate_limiter.check_with_state(
        bucket, key, limit=limit, window_seconds=window_seconds
    )
    if retry_after is None:
        return
    if first_block:
        remote = request.client.host if request.client else None
        request.app.state.store.append_audit_event(
            datetime.now(timezone.utc),
            "rate_limit_triggered",
            None,
            remote,
            getattr(request.state, "request_id", None),
            bucket[:64],
        )
    raise HTTPException(
        status.HTTP_429_TOO_MANY_REQUESTS,
        "Too many requests",
        headers={"Retry-After": str(ceil(retry_after))},
    )


def _authenticate(
    request: Request,
    allowed: set[TokenType],
) -> tuple[TokenType, str, str | None]:
    parsed = parse_bearer_header(request.headers.get("authorization"))
    if parsed is None:
        _record_auth_failure(request, "credential_missing_or_malformed")
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, _GENERIC_UNAUTHORIZED)
    token_type, token = parsed
    if token_type not in allowed:
        _record_auth_failure(request, "wrong_role")
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, _GENERIC_UNAUTHORIZED)

    token_hash = hash_token(token)
    store = request.app.state.store
    if token_type is TokenType.ADMIN:
        valid = store.authenticate_admin(token_hash)
        worker_id = None
    elif token_type is TokenType.WORKER:
        worker_id = store.authenticate_worker(token_hash)
        valid = worker_id is not None
    else:
        valid = False
        worker_id = None
    if not valid:
        _record_auth_failure(request, "credential_invalid_or_revoked")
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, _GENERIC_UNAUTHORIZED)
    if token_type is TokenType.ADMIN:
        _enforce_limit(
            request,
            "admin-request",
            token_hash,
            limit=60,
            window_seconds=60,
        )
    elif token_type is TokenType.WORKER:
        _enforce_limit(
            request,
            "worker-request",
            token_hash,
            limit=60,
            window_seconds=60,
        )
    return token_type, token_hash, worker_id


@router.post(
    "",
    response_model=WorkerEnrollmentResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Enroll a worker with a one-time token",
)
def register_worker(
    registration: WorkerRegistration,
    response: Response,
    request: Request,
    registry: WorkerRegistry = Depends(get_registry),
) -> WorkerEnrollmentResponse:
    """Enroll a worker using an administrator-issued single-use token."""
    parsed = parse_bearer_header(request.headers.get("authorization"))
    if parsed is None or parsed[0] is not TokenType.ENROLLMENT:
        _record_auth_failure(request, "wrong_role_or_malformed_enrollment")
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, _GENERIC_UNAUTHORIZED)

    now = datetime.now(timezone.utc)
    worker_credential = create_token(TokenType.WORKER)
    persisted, result = registry.enroll(
        registration,
        enrollment_token_hash=hash_token(parsed[1]),
        worker_credential_hash=hash_token(worker_credential),
        token_checked_at=now,
    )
    if result == "already_enrolled":
        raise HTTPException(status.HTTP_409_CONFLICT, "Worker already enrolled")
    if result == "capacity":
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "Coordinator worker capacity reached",
        )
    if result is not None:
        _record_auth_failure(request, f"enrollment_{result}")
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, _GENERIC_UNAUTHORIZED)

    if persisted is None:
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, "Enrollment failed")
    response.headers["Cache-Control"] = "no-store"
    response.headers["Location"] = f"{router.prefix}/{persisted.worker_id}"
    return WorkerEnrollmentResponse(
        **persisted.model_dump(),
        worker_credential=worker_credential,
    )


@router.get(
    "",
    response_model=list[Worker],
    summary="List workers",
)
def list_workers(
    request: Request,
    status: WorkerStatus | None = None,
    registry: WorkerRegistry = Depends(get_registry),
) -> list[Worker]:
    """Return registered workers in registration order.

    Use the optional ``status`` query parameter to return only ``online`` or
    ``offline`` workers. Without it, all workers are returned. Both real and
    simulated workers are included; check the ``simulated`` field to tell them
    apart.
    """
    _authenticate(request, {TokenType.ADMIN})
    return registry.list_workers(status=status)


@router.post(
    "/route",
    response_model=RoutingResponse,
    summary="Recommend an eligible worker",
)
def route_workers(
    requirements: RoutingRequirements,
    request: Request,
    registry: WorkerRegistry = Depends(get_registry),
) -> RoutingResponse:
    """Return a read-only, advisory ranking based on reported worker state.

    This endpoint does not reserve resources, assign a task, or contact a
    Worker Agent. Hardware and metrics are self-reported and unverified.
    """
    _authenticate(request, {TokenType.ADMIN})
    timeout = request.app.state.settings.heartbeat_timeout_seconds
    return recommend_workers(
        registry.list_workers(),
        requirements,
        now=datetime.now(timezone.utc),
        metrics_max_age=timedelta(seconds=timeout),
    )


@router.get(
    "/{worker_id}",
    response_model=Worker,
    summary="Get a worker",
    responses={status.HTTP_404_NOT_FOUND: {"description": "Worker not found"}},
)
def get_worker(
    worker_id: str,
    request: Request,
    registry: WorkerRegistry = Depends(get_registry),
) -> Worker:
    """Return a single worker by its ID."""
    _authenticate(request, {TokenType.ADMIN})
    worker = registry.get(worker_id)
    if worker is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Worker '{worker_id}' not found",
        )
    return worker


@admin_router.post(
    "/enrollments",
    response_model=AdminEnrollmentResponse,
    summary="Create a one-time worker enrollment token",
)
def create_enrollment(
    body: AdminEnrollmentRequest,
    request: Request,
    response: Response,
) -> AdminEnrollmentResponse:
    _authenticate(request, {TokenType.ADMIN})
    now = datetime.now(timezone.utc)
    token = create_token(TokenType.ENROLLMENT)
    expires_at = now + _ENROLLMENT_LIFETIME
    request.app.state.store.create_enrollment_token(
        hash_token(token), body.worker_id, now, expires_at
    )
    request.app.state.store.append_audit_event(
        now,
        "enrollment_token_created",
        body.worker_id,
        request.client.host if request.client else None,
        getattr(request.state, "request_id", None),
        None,
    )
    response.headers["Cache-Control"] = "no-store"
    return AdminEnrollmentResponse(enrollment_token=token, expires_at=expires_at)


@admin_router.post("/workers/{worker_id}/revoke")
def revoke_worker_credential(worker_id: str, request: Request) -> dict[str, str]:
    _authenticate(request, {TokenType.ADMIN})
    if not request.app.state.store.revoke_worker_credential(
        worker_id, datetime.now(timezone.utc)
    ):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Worker credential not found")
    return {"status": "revoked"}


@admin_router.post(
    "/credential/rotate",
    response_model=AdminCredentialResponse,
    summary="Rotate the administrator credential",
)
def rotate_admin_credential(
    request: Request,
    response: Response,
) -> AdminCredentialResponse:
    _token_type, current_hash, _worker_id = _authenticate(request, {TokenType.ADMIN})
    credential = create_token(TokenType.ADMIN)
    if not request.app.state.store.create_admin_credential(
        hash_token(credential),
        datetime.now(timezone.utc),
        replacing_hash=current_hash,
    ):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, _GENERIC_UNAUTHORIZED)
    response.headers["Cache-Control"] = "no-store"
    return AdminCredentialResponse(admin_credential=credential)


@admin_router.get("/audit", response_model=list[AuditEvent])
def get_audit_events(request: Request, limit: int = 100) -> list[AuditEvent]:
    _authenticate(request, {TokenType.ADMIN})
    if not 1 <= limit <= 500:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Invalid limit")
    return [
        AuditEvent.model_validate(item)
        for item in request.app.state.store.list_audit_events(limit)
    ]


@router.post(
    "/{worker_id}/heartbeat",
    response_model=Worker,
    summary="Send a worker heartbeat",
    responses={status.HTTP_404_NOT_FOUND: {"description": "Worker not registered"}},
)
def worker_heartbeat(
    worker_id: str,
    request: Request,
    payload: WorkerHeartbeat | None = None,
    registry: WorkerRegistry = Depends(get_registry),
) -> Worker:
    """Record a heartbeat for a registered worker.

    The heartbeat refreshes ``last_seen_at`` and marks the worker online again
    if it had been declared offline. The body is optional; when it contains
    ``metrics``, the live sample is stored and compared with the worker's
    declared limits. Unknown worker IDs return ``404``.
    """
    _token_type, _token_hash, authenticated_worker_id = _authenticate(
        request, {TokenType.WORKER}
    )
    if authenticated_worker_id != worker_id:
        _record_auth_failure(request, "worker_identity_mismatch")
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, _GENERIC_UNAUTHORIZED)
    worker = registry.heartbeat(
        worker_id,
        metrics=payload.metrics if payload is not None else None,
    )
    if worker is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Worker '{worker_id}' not found",
        )
    return worker
