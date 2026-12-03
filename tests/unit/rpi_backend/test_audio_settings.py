"""The Pi owns where the microphone comes from and where replies are heard, and says what it uses (REQ-VOICE-030)."""

import json

import pytest
from api import main as api_main
from api.routers import audio_settings
from fastapi.testclient import TestClient
from services.audio_route import A2DP, BLUETOOTH, CAPTURE, JACK, PLAYBACK, SCO, AudioRouter, Device, Snapshot

pytestmark = pytest.mark.req("REQ-VOICE-030")

HEADSET = "AA:BB:CC:DD:EE:FF"


class Probe:
    def __init__(self, devices=(), bluealsa=False):
        self.devices_ = list(devices)
        self.bluealsa = bluealsa

    def snapshot(self):
        return Snapshot(list(self.devices_), self.bluealsa)

    def devices(self):
        return list(self.devices_)

    def invalidate(self):
        pass


def jack():
    return Device(JACK, PLAYBACK, "plughw:CARD=Headphones,DEV=0", "bcm2835 Headphones")


def headset(profile, direction):
    return Device(BLUETOOTH, direction, f"bluealsa:DEV={HEADSET},PROFILE={profile}", "Jabra", profile, HEADSET)


@pytest.fixture
def setup(monkeypatch, tmp_path):
    monkeypatch.setenv("MIA_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("MIA_AUTH_DISABLED", "1")
    monkeypatch.delenv("AUDIO_OUTPUT_DEVICE", raising=False)
    state = {"probe": Probe([jack()]), "console": False}

    def install(probe=None, console=None):
        if probe is not None:
            state["probe"] = probe
        if console is not None:
            state["console"] = console
        monkeypatch.setattr(
            audio_settings,
            "ROUTER",
            AudioRouter(state["probe"], settings_loader=audio_settings.load, console=lambda: state["console"]),
        )

    install()
    return TestClient(api_main.app), install


@pytest.fixture
def client(setup):
    return setup[0]


def test_defaults_are_wifi_microphone_and_pi_speaker_and_bluetooth_is_unavailable_without_bluealsa(client):
    body = client.get("/audio/settings").json()
    assert (body["mic_transport"], body["reply_output"]) == ("wifi", "pi_speaker")
    caps = body["capabilities"]
    assert caps["bt_audio_available"] is False
    assert caps["mic_transport"] == {"wifi": True, "bluetooth": False}
    assert caps["reply_output"] == {"pi_speaker": True, "bluetooth_phone": False, "phone_speaker": True}
    assert body["route"]["output"]["kind"] == "jack"
    assert body["route"]["output"]["spoken"] == "headphone jack"
    assert body["route"]["input"] is None


@pytest.mark.parametrize("payload", [{"mic_transport": "bluetooth"}, {"reply_output": "bluetooth_phone"}])
def test_an_unavailable_choice_is_refused_and_not_stored(client, tmp_path, payload):
    response = client.put("/audio/settings", json=payload)
    assert response.status_code == 409
    assert response.json()["detail"]["error"] == "unavailable"
    assert not (tmp_path / audio_settings.FILE_NAME).exists()


def test_the_bluetooth_microphone_is_accepted_with_bluealsa_and_effective_only_while_one_is_connected(setup):
    client, install = setup
    install(Probe([jack()], bluealsa=True))
    body = client.put("/audio/settings", json={"mic_transport": "bluetooth"}).json()
    assert body["mic_transport"] == "bluetooth"
    assert body["effective"]["mic_transport"] == "wifi"  # no headset yet
    install(Probe([jack(), headset(A2DP, PLAYBACK), headset(SCO, PLAYBACK), headset(SCO, CAPTURE)], bluealsa=True))
    body = client.get("/audio/settings").json()
    assert body["effective"]["mic_transport"] == "bluetooth"
    assert (body["route"]["output"]["profile"], body["route"]["input"]["profile"]) == ("sco", "sco")


def test_the_phone_speaker_is_effective_only_while_the_phone_console_is_connected(setup):
    client, install = setup
    body = client.put("/audio/settings", json={"reply_output": "phone_speaker"}).json()
    assert body["reply_output"] == "phone_speaker"
    assert body["effective"]["reply_output"] == "pi_speaker"
    install(console=True)
    body = client.get("/audio/settings").json()
    assert body["effective"]["reply_output"] == "phone_speaker"
    assert body["route"]["output"]["kind"] == "phone"


def test_an_unknown_value_is_a_client_error(client):
    assert client.put("/audio/settings", json={"mic_transport": "carrier_pigeon"}).status_code == 422


def test_an_available_choice_is_stored_and_read_back(client, tmp_path):
    response = client.put("/audio/settings", json={"mic_transport": "wifi", "reply_output": "pi_speaker"})
    assert response.status_code == 200
    stored = json.loads((tmp_path / audio_settings.FILE_NAME).read_text())
    assert stored == {"mic_transport": "wifi", "reply_output": "pi_speaker"}


def test_it_never_touches_the_voice_settings_file(client, tmp_path):
    voice = tmp_path / "voice_settings.json"
    voice.write_text('{"verbosity": "quiet"}')
    client.put("/audio/settings", json={"reply_output": "pi_speaker"})
    assert voice.read_text() == '{"verbosity": "quiet"}'


def test_a_damaged_file_gives_the_defaults(client, tmp_path):
    (tmp_path / audio_settings.FILE_NAME).write_text("{not json")
    assert client.get("/audio/settings").json()["mic_transport"] == "wifi"


def test_a_stored_choice_the_pi_can_no_longer_serve_is_reported_not_followed(client, tmp_path):
    (tmp_path / audio_settings.FILE_NAME).write_text(
        json.dumps({"mic_transport": "wifi", "reply_output": "bluetooth_phone"})
    )
    body = client.get("/audio/settings").json()
    assert body["reply_output"] == "bluetooth_phone"
    assert body["effective"]["reply_output"] == "pi_speaker"


@pytest.mark.req("REQ-VOICE-047")
def test_pairing_starts_in_the_background_and_returns_at_once(client, monkeypatch):
    started = []

    class Job:
        state = {"state": "idle"}

        def start(self, address=None, wait=False):
            started.append(address)
            self.state = {"state": "searching"}
            return dict(self.state)

    monkeypatch.setattr(audio_settings, "PAIRING", Job())
    response = client.post("/audio/bluetooth/pair", json={})
    assert response.status_code == 202
    assert response.json()["pairing"]["state"] == "searching"
    assert client.post("/audio/bluetooth/pair", json={"address": "aa:bb:cc:dd:ee:ff"}).status_code == 202
    assert started == [None, HEADSET]
    assert client.post("/audio/bluetooth/pair", json={"address": "nope"}).status_code == 422


@pytest.mark.req("REQ-VOICE-047")
def test_connect_and_list_go_through_bluetoothctl(client, monkeypatch):
    class Bt:
        def connect(self, address):
            return address == HEADSET

        def paired_audio(self):
            return []

    monkeypatch.setattr(audio_settings, "BLUETOOTH", Bt())
    assert client.post("/audio/bluetooth/connect", json={"address": HEADSET}).status_code == 200
    assert client.post("/audio/bluetooth/connect", json={"address": "11:22:33:44:55:66"}).status_code == 409
    assert client.get("/audio/bluetooth").json()["devices"] == []
