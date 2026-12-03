"""The driver asks where MIA is heard and switches it by voice; the router can reach its own API (REQ-VOICE-048)."""

import pytest
from services import voice_command_router as router
from services.voice_fsm.classes import ACTION_CLASSES, effective_class
from services.voice_fsm.types import ActionClass

pytestmark = pytest.mark.req("REQ-VOICE-048")


@pytest.mark.parametrize(
    "said, label",
    [
        ("pair speaker", "pair a bluetooth speaker"),
        ("pair a bluetooth headset", "pair a bluetooth speaker"),
        ("which speaker are you using", "which speaker is in use"),
        ("what microphone is on", "which speaker is in use"),
        ("use the phone speaker", "use the phone speaker"),
        ("switch to the phone speaker", "use the phone speaker"),
        ("use the car speakers", "use the car speaker"),
        ("use the bluetooth speaker", "use the car speaker"),
        ("use the bluetooth microphone", "use the bluetooth microphone"),
        ("use the phone microphone", "use the phone microphone"),
        ("turn lights on", "turn lights on"),
    ],
)
def test_spoken_audio_commands_reach_their_routes(said, label):
    match = router.route_command(said)
    assert match is not None and match[0] == label
    assert match[2] >= router.CONFIRM_THRESHOLD


def test_asking_is_a_reading_and_changing_is_comfort():
    assert effective_class("which speaker is in use", ActionClass.READ) is ActionClass.READ
    for label in (
        "pair a bluetooth speaker",
        "use the phone speaker",
        "use the car speaker",
        "use the bluetooth microphone",
        "use the phone microphone",
    ):
        assert ACTION_CLASSES[label] is ActionClass.COMFORT
        assert effective_class(label, ActionClass.READ) is ActionClass.COMFORT


def test_every_route_label_is_in_the_action_table():
    assert all(label in ACTION_CLASSES for label, _, _ in router.ROUTES)


def test_the_router_sends_the_pis_own_api_key(monkeypatch):
    monkeypatch.setenv("MIA_API_KEY", "k3y")
    assert router.api_headers() == {"X-API-Key": "k3y"}
    monkeypatch.delenv("MIA_API_KEY")
    assert router.api_headers() == {}


def test_call_api_passes_the_key_and_the_action_timeout(monkeypatch):
    seen = {}

    class Response:
        def raise_for_status(self):
            pass

        def json(self):
            return {"ok": True}

    class Client:
        def __init__(self, timeout, headers):
            seen.update(timeout=timeout, headers=headers)

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def post(self, url, json):
            seen["url"] = url
            return Response()

    monkeypatch.setenv("MIA_API_KEY", "k3y")
    monkeypatch.setattr(router, "HTTP_AVAILABLE", True)
    monkeypatch.setattr(router, "httpx", type("httpx", (), {"Client": Client}), raising=False)
    action = dict(next(a for label, _, a in router.ROUTES if label == "pair a bluetooth speaker"))
    assert router.call_api(action["endpoint"], action["method"], action["params"], timeout=action["timeout"]) == {
        "ok": True
    }
    assert seen["headers"] == {"X-API-Key": "k3y"}
    assert seen["timeout"] == 10.0
    assert seen["url"].endswith("/audio/bluetooth/pair")


ROUTE = {
    "mic_transport": "wifi",
    "reply_output": "pi_speaker",
    "effective": {"mic_transport": "wifi", "reply_output": "pi_speaker"},
    "route": {"output": {"kind": "bluetooth", "spoken": "Bluetooth speaker JBL Flip 5"}, "input": None},
}


def test_the_answers_say_what_the_driver_hears():
    assert router._format_audio_route(ROUTE) == (
        "I'm speaking through the Bluetooth speaker JBL Flip 5, and listening to the phone microphone."
    )
    waiting = dict(ROUTE, reply_output="phone_speaker")
    assert "voice screen is open" in router._format_reply_output(waiting)
    no_headset = dict(ROUTE, mic_transport="bluetooth")
    assert "No Bluetooth microphone is connected yet" in router._format_mic(no_headset)
    assert "pairing mode" in router._format_bt_pair({"pairing": {"state": "searching"}})


@pytest.mark.req("REQ-VOICE-051")
@pytest.mark.parametrize(
    "said, label",
    [
        ("car status", "car status"),
        ("how is the car", "car status"),
        ("check the car battery", "car status"),
        ("engine rpm", "engine telemetry"),
        ("what can you do", "feature list"),
    ],
)
def test_the_car_and_help_questions_reach_their_routes(said, label):
    assert router.route_command(said)[0] == label


@pytest.mark.req("REQ-VOICE-051")
def test_car_status_reads_the_canonical_envelope():
    body = {
        "available": True,
        "telemetry": {
            "source": "obd",
            "signals": {
                "battery_voltage": {"value": 12.46},
                "engine_rpm": {"value": 850},
                "coolant_temp_c": {"value": 88.4},
                "ignition": {"value": True},
            },
        },
    }
    assert router._format_telemetry(body) == "Battery 12.5 volts, engine at 850 RPM, coolant 88 degrees."
    body["telemetry"]["source"] = "simulation"
    body["telemetry"]["signals"]["engine_rpm"]["value"] = 0
    assert router._format_telemetry(body).endswith("engine off, coolant 88 degrees. This is simulated data.")
    assert "diagnostic adapter" in router._format_telemetry({"available": False})
    assert ACTION_CLASSES["car status"] is ActionClass.READ
