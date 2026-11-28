"""Pick the audio source for ``mia/audio/raw`` when the phone can be the microphone (ADR-0021, REQ-VOICE-027).

``audio_capture`` stays the only publisher on the audio PUB socket. With ``VOICE_PHONE_MIC=1`` it also binds a
PULL socket that the API's ``/ws/audio`` pushes phone frames to. ``FrameArbiter`` holds those frames in a
drop-oldest queue and, once per 30 ms tick of the one pacer, returns exactly one frame from exactly one source:

- ``phone``: only the phone; ``usb``: only the local device; ``auto``: the phone if a frame arrived less than
  ``fresh_sec`` ago, else the local device if it produced one that recently, else silence.
- Sources are never mixed. A source that is chosen but has nothing ready gives silence for that tick.
- The speaking gate applies to the chosen frame. When the phone gate closes, the buffered phone frames are
  thrown away so they cannot play after the gate reopens.
- Only counts are kept; no audio is written anywhere.
"""

from __future__ import annotations

import logging
import threading
from collections import deque
from typing import Any, Callable, Deque, Optional, Tuple

logger = logging.getLogger(__name__)

FRAME_BYTES = 960  # 480 samples of s16le, 30 ms at 16 kHz
QUEUE_FRAMES = 10
JITTER_FRAMES = 3
FRESH_SEC = 0.5
MODES = ("auto", "usb", "phone")
PHONE = "phone"
LOCAL = "usb"
NONE = "silence"


def audio_source_mode(value: Optional[str]) -> str:
    """``auto`` unless the value names another source; an unknown value keeps ``auto``."""
    mode = (value or "auto").strip().lower()
    return mode if mode in MODES else "auto"


class FrameArbiter:
    def __init__(
        self,
        clock: Callable[[], float],
        mode: str = "auto",
        phone_gate: Any = None,
        local_gate: Any = None,
        frame_bytes: int = FRAME_BYTES,
        capacity: int = QUEUE_FRAMES,
        jitter_frames: int = JITTER_FRAMES,
        fresh_sec: float = FRESH_SEC,
    ) -> None:
        self._clock = clock
        self.mode = audio_source_mode(mode)
        self._phone_gate = phone_gate
        self._local_gate = local_gate
        self._frame_bytes = frame_bytes
        self._capacity = capacity
        self._jitter = jitter_frames
        self._fresh = fresh_sec
        self._lock = threading.Lock()
        self._phone: Deque[bytes] = deque()
        self._local: Deque[bytes] = deque(maxlen=3)
        self._last_phone: Optional[float] = None
        self._last_local: Optional[float] = None
        self._playing = False
        self._silence = b"\x00" * frame_bytes
        self.dropped_bad = 0
        self.dropped_overflow = 0
        self.underruns = 0
        self.ticks = {PHONE: 0, LOCAL: 0, NONE: 0}

    def push_phone(self, pcm: bytes) -> None:
        with self._lock:
            if len(pcm) != self._frame_bytes:
                self.dropped_bad += 1
                return
            if len(self._phone) >= self._capacity:
                self._phone.popleft()
                self.dropped_overflow += 1
            self._phone.append(pcm)
            self._last_phone = self._clock()

    def push_local(self, pcm: bytes) -> None:
        with self._lock:
            if len(pcm) != self._frame_bytes:
                self.dropped_bad += 1
                return
            self._local.append(pcm)
            self._last_local = self._clock()

    def _fresh_since(self, stamp: Optional[float], now: float) -> bool:
        return stamp is not None and now - stamp < self._fresh

    def _choose(self, now: float) -> str:
        if self.mode == PHONE:
            return PHONE
        if self.mode == LOCAL:
            return LOCAL
        if self._fresh_since(self._last_phone, now):
            return PHONE
        if self._fresh_since(self._last_local, now):
            return LOCAL
        return NONE

    def next_frame(self) -> Tuple[str, bytes]:
        """One frame for this tick: ``(source, pcm)`` with the speaking gate applied."""
        with self._lock:
            now = self._clock()
            source = self._choose(now)
            if source != PHONE:
                # Leaving the phone: what is left of it is stale.
                self._phone.clear()
                self._playing = False
            self.ticks[source] += 1
            if source == PHONE:
                return source, self._phone_frame()
            if source == LOCAL:
                pcm = self._local.popleft() if self._local else self._silence
                gate = self._local_gate
                return source, gate.apply(pcm) if gate is not None else pcm
            return source, self._silence

    def _phone_frame(self) -> bytes:
        gate = self._phone_gate
        if gate is not None and not gate.is_open:
            self._phone.clear()
            self._playing = False
            return self._silence
        if not self._playing and len(self._phone) >= self._jitter:
            self._playing = True
        if not self._playing:
            return self._silence
        if self._phone:
            return self._phone.popleft()
        self._playing = False
        self.underruns += 1
        return self._silence

    def stats(self) -> dict:
        with self._lock:
            return {
                "ticks": dict(self.ticks),
                "dropped_bad": self.dropped_bad,
                "dropped_overflow": self.dropped_overflow,
                "underruns": self.underruns,
                "queued": len(self._phone),
            }


class LocalSink:
    """Looks like a PUB socket to the local capture code, but hands the frames to the arbiter."""

    def __init__(self, arbiter: FrameArbiter) -> None:
        self._arbiter = arbiter

    def send_multipart(self, parts, flags=0):  # noqa: ARG002 - same signature as a socket
        self._arbiter.push_local(parts[1])


def run_ingest(
    zmq: Any,
    ctx: Any,
    endpoint: str,
    arbiter: FrameArbiter,
    keep_running: Callable[[], bool],
) -> None:
    """Bind a PULL socket and feed the phone frames to the arbiter until ``keep_running`` is false."""
    pull = ctx.socket(zmq.PULL)
    pull.setsockopt(zmq.LINGER, 0)
    pull.setsockopt(zmq.RCVHWM, 8)
    pull.bind(endpoint)
    try:
        while keep_running():
            if pull.poll(100):
                try:
                    frame = pull.recv(zmq.NOBLOCK)
                except zmq.Again:
                    continue
                arbiter.push_phone(frame)
    finally:
        pull.close()
