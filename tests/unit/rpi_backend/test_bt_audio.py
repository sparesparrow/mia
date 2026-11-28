"""Pairing and keeping Bluetooth speakers and headsets connected, without a radio (ADR-0030, REQ-VOICE-047)."""

import pytest
from services.bt_audio import BluetoothAudio, PairingJob, parse_devices, parse_info, plain, valid_address

pytestmark = pytest.mark.req("REQ-VOICE-047")

SPEAKER = "11:22:33:44:55:66"
PHONE = "22:33:44:55:66:77"

SPEAKER_INFO = """Device 11:22:33:44:55:66 (public)
\tName: JBL Flip 5
\tAlias: JBL Flip 5
\tClass: 0x00240414 (2360340)
\tIcon: audio-card
\tPaired: {paired}
\tBonded: {paired}
\tTrusted: {trusted}
\tBlocked: no
\tConnected: {connected}
\tUUID: Audio Sink                (0000110b-0000-1000-8000-00805f9b34fb)
\tUUID: A/V Remote Control        (0000110e-0000-1000-8000-00805f9b34fb)
\tUUID: Handsfree                 (0000111e-0000-1000-8000-00805f9b34fb)
\tRSSI: 0xffffffc4 (-60)
"""

# A phone offers the gateway and source roles: it is never taken for a speaker.
PHONE_INFO = """Device 22:33:44:55:66:77 (public)
\tName: Pixel
\tIcon: phone
\tPaired: no
\tTrusted: no
\tConnected: no
\tUUID: Audio Source              (0000110a-0000-1000-8000-00805f9b34fb)
\tUUID: Handsfree Audio Gateway   (0000111f-0000-1000-8000-00805f9b34fb)
\tUUID: Headset AG                (00001112-0000-1000-8000-00805f9b34fb)
"""


def speaker(paired="no", trusted="no", connected="no"):
    return SPEAKER_INFO.format(paired=paired, trusted=trusted, connected=connected)


class FakeCtl:
    """Answers bluetoothctl commands from a table; records what was asked."""

    def __init__(self, answers):
        self.answers = answers
        self.calls = []

    def __call__(self, args, timeout):
        self.calls.append(tuple(args))
        answer = self.answers.get(tuple(args))
        return answer() if callable(answer) else answer


def test_info_reads_the_fields_and_recognises_a_speaker():
    device = parse_info(SPEAKER, speaker(paired="yes", trusted="yes", connected="yes"))
    assert (device.name, device.paired, device.trusted, device.connected, device.audio, device.rssi) == (
        "JBL Flip 5",
        True,
        True,
        True,
        True,
        -60,
    )


def test_a_phone_with_only_gateway_roles_is_not_an_audio_device():
    assert parse_info(PHONE, PHONE_INFO).audio is False


def test_colour_codes_from_a_scan_are_ignored():
    scan = "[\x1b[0;92mNEW\x1b[0m] Device 11:22:33:44:55:66 JBL Flip 5\n"
    assert parse_devices(scan) == {SPEAKER: "JBL Flip 5"}
    assert "\x1b" not in plain(scan)


def test_addresses_are_validated():
    assert valid_address(SPEAKER)
    assert not valid_address("11:22:33:44:55")
    assert not valid_address("11:22:33:44:55:66; rm -rf /")


def test_pair_nearest_takes_the_strongest_unpaired_speaker_and_pairs_trusts_and_connects_it():
    connected = {"done": False}

    def info():
        return speaker(paired="yes", trusted="yes", connected="yes") if connected["done"] else speaker()

    def connect():
        connected["done"] = True
        return "Attempting to connect\nConnection successful\n"

    ctl = FakeCtl(
        {
            ("--timeout", "12", "scan", "on"): f"Device {SPEAKER} JBL Flip 5\nDevice {PHONE} Pixel\n",
            ("devices",): "",
            ("info", SPEAKER): info,
            ("info", PHONE): PHONE_INFO,
            ("--agent", "NoInputNoOutput", "pair", SPEAKER): "Attempting to pair\nPairing successful\n",
            ("trust", SPEAKER): "Changing trust succeeded\n",
            ("connect", SPEAKER): connect,
        }
    )
    result = BluetoothAudio(run=ctl).pair_nearest()
    assert result["status"] == "ok"
    assert result["device"]["connected"] is True
    assert ("--agent", "NoInputNoOutput", "pair", PHONE) not in ctl.calls


def test_pairing_reports_why_it_failed():
    ctl = FakeCtl(
        {
            ("info", SPEAKER): speaker(),
            ("--agent", "NoInputNoOutput", "pair", SPEAKER): "Failed to pair: org.bluez.Error.AuthenticationFailed\n",
        }
    )
    assert "pairing mode" in BluetoothAudio(run=ctl).pair(SPEAKER)["message"]
    assert BluetoothAudio(run=FakeCtl({})).pair_nearest()["status"] == "error"
    assert BluetoothAudio(run=FakeCtl({("info", PHONE): PHONE_INFO})).pair(PHONE)["status"] == "error"
    assert BluetoothAudio(run=FakeCtl({})).pair("not-an-address")["status"] == "error"


def test_reconnect_connects_trusted_speakers_and_backs_off_one_that_is_switched_off():
    now = [0.0]
    attempts = []
    ctl = FakeCtl(
        {
            ("show",): "Powered: yes\n",
            ("devices", "Paired"): f"Device {SPEAKER} JBL Flip 5\n",
            ("info", SPEAKER): speaker(paired="yes", trusted="yes", connected="no"),
            ("connect", SPEAKER): lambda: attempts.append(now[0]) or "Failed to connect: org.bluez.Error.Failed\n",
        }
    )
    bt = BluetoothAudio(run=ctl, clock=lambda: now[0])
    for t in range(0, 100, 5):
        now[0] = float(t)
        bt.reconnect_once()
    # 0 s, then after 20 s, then 40 s more: not every pass.
    assert attempts == [0.0, 20.0, 60.0]


def test_reconnect_powers_the_adapter_on_and_skips_untrusted_or_connected_devices():
    ctl = FakeCtl(
        {
            ("show",): "Powered: no\n",
            ("devices", "Paired"): f"Device {SPEAKER} JBL Flip 5\n",
            ("info", SPEAKER): speaker(paired="yes", trusted="no"),
        }
    )
    assert BluetoothAudio(run=ctl).reconnect_once() == []
    assert ("power", "on") in ctl.calls
    assert not any(call[0] == "connect" for call in ctl.calls)


def test_one_pairing_job_at_a_time_and_its_result_is_kept():
    class Bt:
        def pair_nearest(self):
            return {"status": "ok", "message": "connected to JBL Flip 5", "device": {"address": SPEAKER}}

    job = PairingJob(Bt(), clock=lambda: 1.0)
    job.start(wait=True)
    assert job.state["state"] == "connected"
    assert job.state["device"]["address"] == SPEAKER
    assert job.start("bad address")["state"] == "failed"
