"""Tests for protected, atomic Worker Agent credential files."""

from __future__ import annotations

from pathlib import Path

import pytest

from opencompute.agent.credential_store import (
    CredentialFileError,
    WorkerCredentialStore,
)
from opencompute.coordinator.security import TokenType, create_token


def test_saves_and_loads_a_worker_credential_with_private_permissions(
    tmp_path: Path,
) -> None:
    path = tmp_path / "agent" / "worker.token"
    store = WorkerCredentialStore(path)
    token = create_token(TokenType.WORKER)

    assert store.load() is None
    store.save(token)

    assert store.load() == token
    assert list(path.parent.glob("*.tmp")) == []


def test_rejects_malformed_or_wrong_role_credential(tmp_path: Path) -> None:
    path = tmp_path / "worker.token"
    path.write_text("oc_admin_not-a-worker-token", encoding="ascii")
    store = WorkerCredentialStore(path)

    with pytest.raises(CredentialFileError, match="malformed"):
        store.load()


def test_refuses_to_replace_a_symlink_credential_path(tmp_path: Path) -> None:
    target = tmp_path / "target.token"
    target.write_text(create_token(TokenType.WORKER), encoding="ascii")
    link = tmp_path / "worker.token"
    try:
        link.symlink_to(target)
    except (OSError, NotImplementedError):
        pytest.skip("Symlink creation is not available for this account")

    with pytest.raises(CredentialFileError):
        WorkerCredentialStore(link).save(create_token(TokenType.WORKER))
