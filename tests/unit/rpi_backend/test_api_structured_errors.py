"""Structured error response contract tests for the Raspberry Pi API.

// @req REQ-NFR-003
"""
import os
import sys

import pytest
from fastapi.testclient import TestClient

sys.path.insert(
    0,
    os.path.join(
        os.path.dirname(os.path.dirname(__file__)),
        "..", "..", "apps", "rpi-backend", "py-api",
    ),
)

from api.main import app  # noqa: E402

pytestmark = pytest.mark.req("REQ-NFR-003")


def test_http_exception_uses_status_and_message_envelope():
    response = TestClient(app).get("/sessions/does-not-exist")

    assert response.status_code == 404
    assert response.json() == {
        "status": 404,
        "message": "Session not found",
    }


def test_request_validation_uses_status_and_message_envelope():
    response = TestClient(app).post("/command", json={"action": "ping"})

    assert response.status_code == 422
    body = response.json()
    assert body["status"] == 422
    assert body["message"] == "Request validation failed"
    assert "detail" not in body
