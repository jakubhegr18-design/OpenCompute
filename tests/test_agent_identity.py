"""Tests for stable generated worker identities."""

from __future__ import annotations

import re

import pytest

from opencompute.agent import machine_id
from opencompute.agent.machine_id import generate_worker_id

WORKER_ID_FORMAT = re.compile(r"worker-[0-9a-f]{12}")


def test_id_is_stable_for_the_same_machine(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(machine_id, "_machine_material", lambda: b"machine-a")

    first = generate_worker_id()
    second = generate_worker_id()

    assert first == second
    assert WORKER_ID_FORMAT.fullmatch(first)


def test_different_machines_get_different_ids(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(machine_id, "_machine_material", lambda: b"machine-a")
    first = generate_worker_id()

    monkeypatch.setattr(machine_id, "_machine_material", lambda: b"machine-b")
    second = generate_worker_id()

    assert first != second


def test_raw_machine_identity_is_not_exposed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(machine_id, "_machine_material", lambda: b"SECRET-HOSTNAME")

    worker_id = generate_worker_id()

    assert "secret" not in worker_id.lower()
    assert "hostname" not in worker_id.lower()


def test_random_fallback_still_produces_a_valid_id(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(machine_id, "_machine_material", lambda: None)

    assert WORKER_ID_FORMAT.fullmatch(generate_worker_id())


def test_machine_material_tolerates_failing_sources(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def failing_source() -> bytes:
        raise OSError("not available")

    monkeypatch.setattr(machine_id, "_windows_machine_guid", failing_source)
    monkeypatch.setattr(machine_id, "_linux_machine_id", failing_source)
    monkeypatch.setattr(machine_id, "_hostname_and_mac", lambda: b"fallback")

    assert machine_id._machine_material() == b"fallback"
