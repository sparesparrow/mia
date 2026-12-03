"""
Contract tests verifying RPi API response shapes match what Android expects.
Uses FastAPI TestClient to test endpoints without a running server.
"""
import sys
import os
import asyncio
import json
import zmq
import pytest

# Add py-api to path so we can import the app
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(__file__)), '..', '..', 'apps', 'rpi-backend', 'py-api'))

from fastapi.testclient import TestClient
from api import main as api_main
from api.main import app

pytestmark = pytest.mark.req("REQ-NET-002", "REQ-NET-006")


@pytest.fixture
def client():
    return TestClient(app)


def _clear_api_runtime_state():
    api_main.telemetry_cache.clear()
    api_main.device_registry_simple.clear()

    registry = getattr(api_main, "device_registry", None)
    if registry is not None:
        registry._persistence_path = None
        with registry._lock:
            registry._devices.clear()


class TestDevicesContract:
    """GET /devices must return {devices: [...], count: int, timestamp: str}."""

    def test_list_devices_shape(self, client):
        resp = client.get("/devices")
        assert resp.status_code == 200
        body = resp.json()
        assert "devices" in body
        assert isinstance(body["devices"], list)
        assert "count" in body
        assert isinstance(body["count"], int)
        assert "timestamp" in body

    def test_get_device_alias_404(self, client):
        resp = client.get("/devices/nonexistent-device")
        assert resp.status_code in (404, 503)

    def test_delete_device_alias_404(self, client):
        resp = client.delete("/devices/nonexistent-device")
        assert resp.status_code in (404, 503)


class TestCommandContract:
    """POST /command accepts both 'device' and 'device_id' fields."""

    def test_command_with_device_field(self, client):
        resp = client.post("/command", json={
            "device": "test-device",
            "action": "ping"
        })
        # May timeout on ZMQ but should not be a 422 validation error
        assert resp.status_code != 422

    def test_command_with_device_id_field(self, client):
        resp = client.post("/command", json={
            "device_id": "test-device",
            "action": "ping"
        })
        assert resp.status_code != 422

    def test_command_without_device_rejects(self, client):
        resp = client.post("/command", json={
            "action": "ping"
        })
        assert resp.status_code == 422


class TestStatusContract:
    """GET /status must return nested memory/cpu structure."""

    def test_status_shape(self, client):
        resp = client.get("/status")
        assert resp.status_code == 200
        body = resp.json()
        assert "status" in body
        assert "uptime_seconds" in body
        assert "memory" in body
        assert isinstance(body["memory"], dict)
        assert "cpu" in body
        assert isinstance(body["cpu"], dict)
        assert "timestamp" in body


class TestTelemetryContract:
    """GET /telemetry should surface MCU serial bridge data by device_id."""

    def test_telemetry_contains_mcu_payload(self, client):
        _clear_api_runtime_state()
        api_main._handle_mcu_telemetry(
            {
                "device_id": "esp32-obd-001",
                "device_type": "esp32",
                "adc_value": 512,
                "pot1": 512,
            }
        )

        resp = client.get("/telemetry")
        assert resp.status_code == 200
        body = resp.json()
        assert body["telemetry"]["esp32-obd-001"]["adc_value"] == 512
        assert body["telemetry"]["esp32-obd-001"]["source"] == "mcu/telemetry"

    def test_obd_telemetry_is_cached_under_its_device_id(self, client):
        _clear_api_runtime_state()
        api_main._transport_health["obd_telemetry"].update(
            {"connected": False, "last_message_at": None, "message_count": 0}
        )
        device_id = api_main._handle_obd_telemetry({
            "device_id": "obd_worker",
            "engine_rpm": 2500,
            "speed_kmh": 60,
            "coolant_temp_c": 85,
            "timestamp": "2026-12-03T12:00:00",
        })
        assert device_id == "obd_worker"
        entry = api_main.telemetry_cache[device_id]
        assert entry["engine_rpm"] == 2500
        assert entry["source"] == "obd/telemetry"
        assert entry["source_timestamp"] == "2026-12-03T12:00:00"
        assert api_main._transport_health["obd_telemetry"]["message_count"] == 1

    def test_devices_reflect_serial_bridge_status(self, client):
        _clear_api_runtime_state()
        api_main._handle_mcu_status(
            {
                "event": "connected",
                "device": "/dev/ttyUSB0",
            }
        )

        resp = client.get("/devices")
        assert resp.status_code == 200
        body = resp.json()
        devices = {device["device_id"]: device for device in body["devices"]}
        assert "serial-ttyUSB0" in devices
        assert devices["serial-ttyUSB0"]["status"] == "online"


def test_obd_json_pub_reaches_api_consumer():
    _clear_api_runtime_state()
    api_main._transport_health["obd_telemetry"].update(
        {"connected": False, "last_message_at": None, "message_count": 0}
    )

    async def exercise_transport():
        publisher_context = zmq.Context()
        publisher = publisher_context.socket(zmq.PUB)
        publisher.bind("tcp://127.0.0.1:*")
        endpoint = publisher.getsockopt(zmq.LAST_ENDPOINT).decode("ascii")
        consumer = asyncio.create_task(api_main.consume_obd_telemetry(endpoint))
        try:
            await asyncio.sleep(0.2)  # allow the SUB subscription to propagate
            payload = {
                "device_id": "obd_worker",
                "engine_rpm": 1800,
                "speed_kmh": 42,
                "coolant_temp_c": 88,
                "timestamp": "2026-12-03T12:00:00",
            }
            await publisher.send_multipart([b"obd/telemetry", json.dumps(payload).encode()])
            for _ in range(100):
                if api_main.telemetry_cache.get("obd_worker", {}).get("source") == "obd/telemetry":
                    break
                await asyncio.sleep(0.02)

            assert api_main.telemetry_cache["obd_worker"]["engine_rpm"] == 1800
            assert api_main._transport_health["obd_telemetry"]["message_count"] == 1
        finally:
            consumer.cancel()
            with pytest.raises(asyncio.CancelledError):
                await consumer
            publisher.close(0)
            publisher_context.term()

    asyncio.run(exercise_transport())


class TestSessionLifecycle:
    """Session CRUD + handoff/resume flow."""

    def test_create_session(self, client):
        resp = client.post("/sessions", json={
            "client_type": "android",
            "client_name": "Test Phone"
        })
        assert resp.status_code == 200
        body = resp.json()
        assert "session" in body
        session = body["session"]
        assert "session_id" in session
        assert session["client_type"] == "android"
        assert session["client_name"] == "Test Phone"

    def test_get_session(self, client):
        # Create first
        create_resp = client.post("/sessions", json={
            "client_type": "android",
            "client_name": "Test Phone"
        })
        sid = create_resp.json()["session"]["session_id"]

        resp = client.get(f"/sessions/{sid}")
        assert resp.status_code == 200
        assert resp.json()["session"]["session_id"] == sid

    def test_update_session_subscriptions(self, client):
        create_resp = client.post("/sessions", json={
            "client_type": "android",
            "client_name": "Test Phone"
        })
        sid = create_resp.json()["session"]["session_id"]

        resp = client.patch(f"/sessions/{sid}", json={
            "device_subscriptions": ["esp32-obd-001", "pi-gateway-001"]
        })
        assert resp.status_code == 200
        assert resp.json()["session"]["device_subscriptions"] == [
            "esp32-obd-001", "pi-gateway-001"
        ]

    def test_handoff_and_resume(self, client):
        # Create session
        create_resp = client.post("/sessions", json={
            "client_type": "android",
            "client_name": "Phone"
        })
        sid = create_resp.json()["session"]["session_id"]

        # Generate handoff token
        handoff_resp = client.post(f"/sessions/{sid}/handoff")
        assert handoff_resp.status_code == 200
        token = handoff_resp.json()["handoff_token"]
        assert handoff_resp.json()["expires_in_seconds"] == 300

        # Resume with token
        resume_resp = client.post("/sessions/resume", json={
            "handoff_token": token
        })
        assert resume_resp.status_code == 200
        assert resume_resp.json()["session"]["session_id"] == sid

        # Token is consumed — second resume fails
        resume_resp2 = client.post("/sessions/resume", json={
            "handoff_token": token
        })
        assert resume_resp2.status_code == 401

    def test_delete_session(self, client):
        create_resp = client.post("/sessions", json={
            "client_type": "web",
            "client_name": "Dashboard"
        })
        sid = create_resp.json()["session"]["session_id"]

        resp = client.delete(f"/sessions/{sid}")
        assert resp.status_code == 200

        # Should be gone
        resp2 = client.get(f"/sessions/{sid}")
        assert resp2.status_code == 404

    def test_get_nonexistent_session(self, client):
        resp = client.get("/sessions/nonexistent-id")
        assert resp.status_code == 404

    def test_resume_invalid_token(self, client):
        resp = client.post("/sessions/resume", json={
            "handoff_token": "invalid-token-123"
        })
        assert resp.status_code == 401
