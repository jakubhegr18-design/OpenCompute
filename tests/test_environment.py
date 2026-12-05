"""Smoke test: verifies the installed FastAPI stack works on this machine/Python.

This does not test OpenCompute features yet. It only proves that the
environment from Phase 1 is functional.
"""

from fastapi import FastAPI
from fastapi.testclient import TestClient


def test_fastapi_stack_works() -> None:
    app = FastAPI()

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    client = TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 50000))
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
