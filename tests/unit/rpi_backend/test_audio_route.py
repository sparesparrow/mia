"""Where MIA is heard follows the devices that are really there (ADR-0031, REQ-VOICE-045, REQ-VOICE-046)."""

import os
import time

import pytest
from services import audio_route
from services.audio_route import (
    A2DP,
    BLUETOOTH,
    CAPTURE,
    JACK,
    PLAYBACK,
    SCO,
    USB,
    AudioProbe,
    AudioRouter,
    Device,
    choose_input,
    choose_output,
    console_alive,
    load_settings,
    output_order,
    parse_alsa_cards,
    parse_bluealsa_pcms,
    parse_bluetooth_names,
    touch_console_alive,
)

pytestmark = pytest.mark.req("REQ-VOICE-045")

APLAY_PI = """**** List of PLAYBACK Hardware Devices ****
card 0: Headphones [bcm2835 Headphones], device 0: bcm2835 Headphones [bcm2835 Headphones]
  Subdevices: 8/8
  Subdevice #0: subdevice #0
card 1: vc4hdmi0 [vc4-hdmi-0], device 0: MAI PCM i2s-hifi-0 [MAI PCM i2s-hifi-0]
  Subdevices: 1/1
card 2: Device [USB Audio Device], device 0: USB Audio [USB Audio]
  Subdevices: 1/1
card 3: Loopback [Loopback], device 0: Loopback PCM [Loopback PCM]
"""

ARECORD_USB = """**** List of CAPTURE Hardware Devices ****
card 2: Device [USB Audio Device], device 0: USB Audio [USB Audio]
  Subdevices: 1/1
"""

SPEAKER = "11:22:33:44:55:66"
HEADSET = "AA:BB:CC:DD:EE:FF"

PCMS = """/org/bluealsa/hci0/dev_11_22_33_44_55_66/a2dpsrc/sink
/org/bluealsa/hci0/dev_AA_BB_CC_DD_EE_FF/a2dpsrc/sink
/org/bluealsa/hci0/dev_AA_BB_CC_DD_EE_FF/hfpag/sink
/org/bluealsa/hci0/dev_AA_BB_CC_DD_EE_FF/hfpag/source
"""

NAMES = "Device 11:22:33:44:55:66 JBL Flip 5\nDevice AA:BB:CC:DD:EE:FF Jabra Speak 510\n"

WIFI = {"mic_transport": "wifi", "reply_output": "pi_speaker"}
BT_MIC = {"mic_transport": "bluetooth", "reply_output": "pi_speaker"}
PHONE_OUT = {"mic_transport": "wifi", "reply_output": "phone_speaker"}


def jack():
    return Device(JACK, PLAYBACK, "plughw:CARD=Headphones,DEV=0", "bcm2835 Headphones")


def usb_out():
    return Device(USB, PLAYBACK, "plughw:CARD=Device,DEV=0", "USB Audio Device")


def usb_in():
    return Device(USB, CAPTURE, "plughw:CARD=Device,DEV=0", "USB Audio Device")


def bt(address=SPEAKER, profile=A2DP, direction=PLAYBACK, name="JBL Flip 5"):
    return Device(BLUETOOTH, direction, f"bluealsa:DEV={address},PROFILE={profile}", name, profile, address)


# ── Parsers ────────────────────────────────────────────────────────────────


def test_alsa_cards_name_the_jack_hdmi_and_usb_and_skip_loopback():
    devices = parse_alsa_cards(APLAY_PI, PLAYBACK)
    assert [(d.kind, d.alsa) for d in devices] == [
        (JACK, "plughw:CARD=Headphones,DEV=0"),
        ("hdmi", "plughw:CARD=vc4hdmi0,DEV=0"),
        (USB, "plughw:CARD=Device,DEV=0"),
    ]


def test_a_jack_microphone_is_a_usb_capture_card_because_the_pi_has_no_analogue_input():
    assert [(d.kind, d.direction) for d in parse_alsa_cards(ARECORD_USB, CAPTURE)] == [(USB, CAPTURE)]
    # The Pi's own jack never shows up as a microphone.
    assert parse_alsa_cards(APLAY_PI.replace("PLAYBACK", "CAPTURE"), CAPTURE)[0].kind == USB


def test_bluealsa_pcms_become_a_speaker_and_a_headset_with_its_microphone():
    devices = parse_bluealsa_pcms(PCMS, parse_bluetooth_names(NAMES))
    assert [(d.address, d.profile, d.direction, d.name) for d in devices] == [
        (SPEAKER, A2DP, PLAYBACK, "JBL Flip 5"),
        (HEADSET, A2DP, PLAYBACK, "Jabra Speak 510"),
        (HEADSET, SCO, PLAYBACK, "Jabra Speak 510"),
        (HEADSET, SCO, CAPTURE, "Jabra Speak 510"),
    ]
    assert devices[0].alsa == f"bluealsa:DEV={SPEAKER},PROFILE=a2dp"
    assert devices[3].alsa == f"bluealsa:DEV={HEADSET},PROFILE=sco"


def test_hfp_and_hsp_of_one_headset_are_one_call_link():
    text = PCMS + "/org/bluealsa/hci0/dev_AA_BB_CC_DD_EE_FF/hspag/source\n"
    captures = [d for d in parse_bluealsa_pcms(text) if d.direction == CAPTURE]
    assert len(captures) == 1


def test_an_unknown_name_is_the_address():
    assert parse_bluealsa_pcms(PCMS)[0].name == SPEAKER


# ── Output policy ──────────────────────────────────────────────────────────


def test_a_connected_bluetooth_speaker_wins_then_usb_then_the_jack():
    devices = [jack(), usb_out(), bt()]
    assert choose_output(devices, WIFI).kind == BLUETOOTH
    assert choose_output([jack(), usb_out()], WIFI).kind == USB
    assert choose_output([jack()], WIFI).kind == JACK
    assert choose_output([], WIFI).kind == "none"


def test_the_order_is_configurable_and_unknown_names_are_ignored():
    assert output_order("jack, usb ,bogus") == (JACK, USB)
    assert output_order("") == audio_route.DEFAULT_OUTPUT_ORDER
    assert choose_output([jack(), bt()], WIFI, order=(JACK, BLUETOOTH)).kind == JACK


def test_a_device_that_just_failed_is_skipped_for_the_next_one():
    devices = [jack(), bt()]
    route = choose_output(devices, WIFI, exclude=[bt().alsa])
    assert route.kind == JACK


def test_a_speaker_plays_music_quality_unless_its_microphone_is_in_use():
    devices = [bt(HEADSET, A2DP), bt(HEADSET, SCO), bt(HEADSET, SCO, CAPTURE)]
    assert choose_output(devices, WIFI).profile == A2DP
    in_call = choose_output(devices, BT_MIC)
    assert (in_call.profile, in_call.address) == (SCO, HEADSET)


def test_the_phone_speaks_only_while_its_console_is_connected():
    devices = [jack()]
    assert choose_output(devices, PHONE_OUT, phone_console=True).kind == "phone"
    assert choose_output(devices, PHONE_OUT, phone_console=False).kind == JACK
    assert choose_output(devices, WIFI, phone_console=True).kind == JACK


def test_audio_output_device_still_wins_over_everything():
    route = choose_output([bt()], PHONE_OUT, phone_console=True, fixed="hw:5,0")
    assert (route.kind, route.alsa) == ("fixed", "hw:5,0")


def test_the_route_says_what_the_driver_hears():
    assert choose_output([bt()], WIFI).spoken == "Bluetooth speaker JBL Flip 5"
    assert choose_output([jack()], WIFI).spoken == "headphone jack"


# ── Input policy ───────────────────────────────────────────────────────────


@pytest.mark.req("REQ-VOICE-046")
def test_a_bluetooth_microphone_is_used_only_when_the_driver_chose_it():
    devices = [usb_in(), bt(HEADSET, SCO, CAPTURE)]
    assert choose_input(devices, BT_MIC).kind == BLUETOOTH
    assert choose_input(devices, WIFI).kind == USB  # the phone first, the USB microphone as the local fallback
    assert choose_input([bt(HEADSET, SCO, CAPTURE)], WIFI) is None
    assert choose_input([usb_in()], BT_MIC).kind == USB  # no headset yet: the USB microphone meanwhile
    assert choose_input([], WIFI) is None


# ── Settings, heartbeat, probe ─────────────────────────────────────────────


def test_settings_default_on_a_missing_damaged_or_unknown_file(tmp_path):
    path = tmp_path / "audio_settings.json"
    assert load_settings(path) == WIFI
    path.write_text("{oops")
    assert load_settings(path) == WIFI
    path.write_text('{"mic_transport": "carrier_pigeon", "reply_output": "phone_speaker"}')
    assert load_settings(path) == PHONE_OUT


def test_the_console_heartbeat_goes_stale(tmp_path, monkeypatch):
    monkeypatch.setenv("MIA_RUNTIME_DIR", str(tmp_path / "run"))
    assert console_alive() is False
    touch_console_alive()
    assert console_alive() is True
    old = time.time() - 60
    os.utime(tmp_path / "run" / audio_route.CONSOLE_ALIVE_FILE, (old, old))
    assert console_alive() is False


class Runner:
    def __init__(self, outputs):
        self.outputs = outputs
        self.calls = []

    def __call__(self, cmd):
        self.calls.append(tuple(cmd))
        return self.outputs.get(tuple(cmd[:2]))


def test_the_probe_reads_alsa_and_bluealsa_and_caches_for_its_ttl():
    run = Runner(
        {
            ("aplay", "-l"): APLAY_PI,
            ("arecord", "-l"): ARECORD_USB,
            ("bluealsa-cli", "list-pcms"): PCMS,
            ("bluetoothctl", "devices"): NAMES,
        }
    )
    now = [0.0]
    probe = AudioProbe(run=run, clock=lambda: now[0], ttl=3.0)
    snap = probe.snapshot()
    assert snap.bluealsa_running is True
    assert {d.kind for d in snap.devices} == {JACK, "hdmi", USB, BLUETOOTH}
    calls = len(run.calls)
    probe.snapshot()
    assert len(run.calls) == calls  # cached
    now[0] = 3.5
    probe.snapshot()
    assert len(run.calls) == 2 * calls
    probe.invalidate()
    probe.snapshot()
    assert len(run.calls) == 3 * calls


def test_without_bluealsa_only_alsa_devices_are_found():
    probe = AudioProbe(run=Runner({("aplay", "-l"): APLAY_PI}), clock=lambda: 0.0)
    snap = probe.snapshot()
    assert snap.bluealsa_running is False
    assert BLUETOOTH not in {d.kind for d in snap.devices}


def test_the_router_combines_probe_settings_and_heartbeat(monkeypatch):
    monkeypatch.delenv("AUDIO_OUTPUT_DEVICE", raising=False)
    monkeypatch.delenv("AUDIO_OUTPUT_ORDER", raising=False)

    class Probe:
        def devices(self):
            return [jack(), bt()]

    router = AudioRouter(Probe(), settings_loader=lambda: dict(PHONE_OUT), console=lambda: False)
    assert router.output().kind == BLUETOOTH
    router = AudioRouter(Probe(), settings_loader=lambda: dict(PHONE_OUT), console=lambda: True)
    assert router.output().kind == "phone"
    monkeypatch.setenv("AUDIO_OUTPUT_DEVICE", "hw:9,0")
    assert router.output().kind == "fixed"
