"""The microphone follows devices that come and go, and the 30 ms tick never stops (ADR-0030, REQ-VOICE-046)."""

from dataclasses import dataclass

import pytest
from services.capture_supervisor import CaptureSupervisor

pytestmark = pytest.mark.req("REQ-VOICE-046")

FRAME = 960


@dataclass(frozen=True)
class Dev:
    alsa: str
    name: str = "mic"


class Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


class Stream:
    def __init__(self, frames, clock, frame_sec=0.03):
        self.frames = list(frames)
        self.clock = clock
        self.frame_sec = frame_sec
        self.closed = False

    def read(self, size):
        self.clock.now += self.frame_sec  # the device's clock paces the loop
        return self.frames.pop(0) if self.frames else b""

    def close(self):
        self.closed = True


def harness(resolutions, streams, stop_after, reprobe=0.3):
    """``resolutions`` is what the policy answers, in turn; ``streams`` maps an ALSA name to its frames."""
    clock = Clock()
    published = []
    opened = {}
    answers = list(resolutions)

    def resolve():
        return answers.pop(0) if len(answers) > 1 else answers[0]

    def open_stream(alsa):
        if streams.get(alsa) is None:
            raise OSError("no such device")
        opened[alsa] = Stream(streams[alsa], clock)
        return opened[alsa]

    sup = CaptureSupervisor(
        resolve=resolve,
        open_stream=open_stream,
        frame_for=lambda local: local if local is not None else b"S" * FRAME,
        publish=published.append,
        running=lambda: len(published) < stop_after,
        clock=clock,
        sleep=clock.sleep,
        frame_bytes=FRAME,
        frame_sec=0.03,
        reprobe_sec=reprobe,
    )
    return sup, published, opened, clock


def test_without_a_microphone_it_paces_silence_and_keeps_asking():
    sup, published, _, clock = harness([None], {}, stop_after=50)
    sup.run()
    assert set(published) == {b"S" * FRAME}
    assert clock.now == pytest.approx(49 * 0.03, abs=0.04)  # one frame every 30 ms, no burst


def test_a_microphone_that_appears_later_is_picked_up():
    usb = Dev("plughw:CARD=Device,DEV=0")
    sup, published, opened, _ = harness([None, usb], {usb.alsa: [b"U" * FRAME] * 100}, stop_after=40)
    sup.run()
    assert b"S" * FRAME in published and b"U" * FRAME in published
    assert published.index(b"U" * FRAME) > 0
    assert sup.current == usb.alsa


def test_a_microphone_that_stops_delivering_falls_back_to_silence_and_is_closed():
    bt = Dev("bluealsa:DEV=AA:BB:CC:DD:EE:FF,PROFILE=sco")
    sup, published, opened, _ = harness([bt, None], {bt.alsa: [b"B" * FRAME] * 3 + [b"B" * 10]}, stop_after=20)
    sup.run()
    assert published[:3] == [b"B" * FRAME] * 3
    assert set(published[3:]) == {b"S" * FRAME}
    assert opened[bt.alsa].closed
    assert sup.losses == 1


def test_it_switches_when_a_better_microphone_is_chosen():
    usb, bt = Dev("usb"), Dev("bt")
    sup, published, opened, _ = harness(
        [usb, usb, bt], {"usb": [b"U" * FRAME] * 100, "bt": [b"B" * FRAME] * 100}, stop_after=60
    )
    sup.run()
    assert b"U" * FRAME in published and b"B" * FRAME in published
    assert opened["usb"].closed
    assert sup.current == "bt"


def test_a_device_that_cannot_be_opened_does_not_stop_the_tick():
    sup, published, _, _ = harness([Dev("gone")], {"gone": None}, stop_after=15)
    sup.run()
    assert set(published) == {b"S" * FRAME}


def test_a_probe_that_raises_is_treated_as_no_microphone():
    clock = Clock()
    published = []

    def boom():
        raise RuntimeError("bluealsa-cli exploded")

    CaptureSupervisor(
        resolve=boom,
        open_stream=lambda alsa: None,
        frame_for=lambda local: b"S" * FRAME,
        publish=published.append,
        running=lambda: len(published) < 5,
        clock=clock,
        sleep=clock.sleep,
    ).run()
    assert len(published) == 5
