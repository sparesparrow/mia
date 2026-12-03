"""Speech reaches a speaker that works, or the phone, and never silently nowhere (ADR-0031, REQ-VOICE-045)."""

import pytest
from services import tts_service
from services.audio_route import Route
from services.tts_service import Audio, deliver, play_command

pytestmark = pytest.mark.req("REQ-VOICE-045")

ONE_SECOND = Audio(b"\x00\x00" * 22050, 22050)


class Probe:
    def __init__(self):
        self.invalidated = 0

    def invalidate(self):
        self.invalidated += 1


class Router:
    """Hands out routes in order, skipping the excluded ones, like ``AudioRouter.output``."""

    def __init__(self, *routes):
        self.routes = routes
        self.probe = Probe()
        self.excludes = []

    def output(self, exclude=()):
        self.excludes.append(list(exclude))
        for route in self.routes:
            if route.alsa not in exclude:
                return route
        return Route("none", reason="nothing left")


BT = Route("bluetooth", "bluealsa:DEV=11:22:33:44:55:66,PROFILE=a2dp", "JBL")
JACK = Route("jack", "plughw:CARD=Headphones,DEV=0", "bcm2835 Headphones")


def test_a_bluetooth_speaker_that_fails_hands_the_same_utterance_to_the_next_device():
    played = []

    def player(audio, alsa):
        played.append(alsa)
        return alsa == JACK.alsa

    router = Router(BT, JACK)
    assert deliver(ONE_SECOND, router, player=player) == (True, "jack")
    assert played == [BT.alsa, JACK.alsa]
    assert router.excludes == [[], [BT.alsa]]
    assert router.probe.invalidated == 1


def test_the_phone_speaks_and_the_pi_waits_as_long_as_the_speech_lasts():
    waited = []
    router = Router(Route("phone", None, "phone"))
    assert deliver(
        ONE_SECOND, router, player=lambda a, d: pytest.fail("the Pi must stay silent"), wait=waited.append
    ) == (
        True,
        "phone",
    )
    assert waited == [pytest.approx(1.0)]


def test_with_no_speaker_at_all_the_utterance_is_reported_unspoken():
    assert deliver(ONE_SECOND, Router(), player=lambda a, d: True) == (False, "none")


def test_every_device_failing_ends_after_the_attempts():
    router = Router(BT, JACK)
    assert deliver(ONE_SECOND, router, player=lambda a, d: False) == (False, "none")


def test_raw_piper_audio_and_an_espeak_wav_get_the_right_aplay_arguments():
    assert play_command(ONE_SECOND, "bluealsa:DEV=X,PROFILE=a2dp") == [
        "aplay",
        "-q",
        "-D",
        "bluealsa:DEV=X,PROFILE=a2dp",
        "-r",
        "22050",
        "-f",
        "S16_LE",
        "-t",
        "raw",
        "-c",
        "1",
    ]
    assert play_command(Audio(b"RIFF" + b"\x00" * 100, None), None) == ["aplay", "-q"]


def test_durations_come_from_the_audio_itself():
    assert ONE_SECOND.seconds == pytest.approx(1.0)
    assert Audio(b"\x00" * (44 + 44100), None).seconds == pytest.approx(1.0)


def test_speak_synthesizes_once_and_delivers(monkeypatch):
    calls = []
    monkeypatch.setattr(tts_service, "synthesize", lambda text, message=None: calls.append(text) or ONE_SECOND)
    router = Router(JACK)
    monkeypatch.setattr(tts_service, "play", lambda audio, alsa: True)
    assert tts_service.speak("hello", {}, router=router) is True
    assert calls == ["hello"]
    monkeypatch.setattr(tts_service, "synthesize", lambda text, message=None: None)
    assert tts_service.speak("hello", {}, router=router) is False
