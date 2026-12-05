"""Opaque role-separated tokens used by Coordinator authentication."""

from __future__ import annotations

import hashlib
import secrets
from enum import StrEnum


class TokenType(StrEnum):
    """Credential roles; each type has a separate persistent lookup table."""

    WORKER = "worker"
    ADMIN = "admin"
    ENROLLMENT = "enrollment"


_PREFIXES = {
    TokenType.WORKER: "oc_worker_",
    TokenType.ADMIN: "oc_admin_",
    TokenType.ENROLLMENT: "oc_enroll_",
}
_TOKEN_BODY_LENGTH = 43


def create_token(token_type: TokenType) -> str:
    """Return a prefixed token containing 256 bits of CSPRNG entropy."""
    return _PREFIXES[token_type] + secrets.token_urlsafe(32)


def hash_token(token: str) -> str:
    """Return the SHA-256 digest stored by the Coordinator, never the token."""
    return hashlib.sha256(token.encode("ascii")).hexdigest()


def parse_bearer_header(value: str | None) -> tuple[TokenType, str] | None:
    """Parse one strict Authorization bearer value and its claimed role."""
    if value is None:
        return None
    parts = value.split()
    if len(parts) != 2 or parts[0].lower() != "bearer":
        return None
    token = parts[1]
    token_type = next(
        (kind for kind, prefix in _PREFIXES.items() if token.startswith(prefix)),
        None,
    )
    if token_type is None:
        return None
    body = token[len(_PREFIXES[token_type]) :]
    if len(body) != _TOKEN_BODY_LENGTH or any(
        char not in "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_"
        for char in body
    ):
        return None
    return token_type, token
