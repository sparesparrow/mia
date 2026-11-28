"""Record from whichever local microphone the policy picks, and survive it disappearing (ADR-0030, REQ-VOICE-046).

``audio_capture`` used to open one sound device at start-up and fall back to silence for good when there was none.
In a car the microphone comes and goes: a Bluetooth headset connects after the engine starts, a USB adapter is
plugged in, a speakerphone runs out of battery. The supervisor keeps one loop running for the life of the service:

- With a device, it reads 30 ms frames from ``arecord`` (any ALSA name: a USB card, ``bluealsa:...,PROFILE=sco``),
  and the device's own clock paces the loop.
- Without one, or after a read stalls or ends, it paces itself with silence, so the phone's microphone and the
  wake word keep their 30 ms tick, and asks the policy again every ``reprobe_sec``.
- While recording it also asks again every ``reprobe_sec`` and switches when a better device appeared (the driver
  chose the Bluetooth microphone and the headset just connected).

Every frame goes through ``frame_for(local)``, which is ``MicSource.next_frame``: the phone still wins while it
streams, and the speaking gate still mutes MIA's own voice. The clock, sleep, policy and stream opener are injected.
"""

from __future__ import annotations

import logging
import os
import select
import subprocess
from typing import Callable, Optional, Protocol

logger = logging.getLogger("mia.capture_supervisor")


class Stream(Protocol):
    def read(self, size: int) -> bytes: ...

    def close(self) -> None: ...


class ArecordStream:
    """Raw 16 kHz mono S16_LE from ``arecord``; a read that gets nothing for ``stall_sec`` returns what it has."""

    def __init__(self, alsa: str, rate: int = 16000, stall_sec: float = 1.0) -> None:
        self._stall = stall_sec
        self._proc = subprocess.Popen(
            [
                "arecord",
                "-q",
                "-D",
                alsa,
                "-f",
                "S16_LE",
                "-r",
                str(rate),
                "-c",
                "1",
                "-t",
                "raw",
                "--buffer-time=200000",
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        )
        self._fd = self._proc.stdout.fileno()

    def read(self, size: int) -> bytes:
        chunks = []
        got = 0
        while got < size:
            ready, _, _ = select.select([self._fd], [], [], self._stall)
            if not ready:
                break  # the device stopped delivering (a Bluetooth link dropped without closing)
            chunk = os.read(self._fd, size - got)
            if not chunk:
                break  # arecord exited: the device is gone
            chunks.append(chunk)
            got += len(chunk)
        return b"".join(chunks)

    def close(self) -> None:
        try:
            self._proc.terminate()
            self._proc.wait(timeout=2)
        except Exception:  # pragma: no cover - best effort
            self._proc.kill()


class CaptureSupervisor:
    def __init__(
        self,
        resolve: Callable[[], Optional[object]],
        open_stream: Callable[[str], Stream],
        frame_for: Callable[[Optional[bytes]], bytes],
        publish: Callable[[bytes], None],
        running: Callable[[], bool],
        clock: Callable[[], float],
        sleep: Callable[[float], None],
        frame_bytes: int = 960,
        frame_sec: float = 0.03,
        reprobe_sec: float = 5.0,
    ) -> None:
        self._resolve = resolve
        self._open = open_stream
        self._frame_for = frame_for
        self._publish = publish
        self._running = running
        self._clock = clock
        self._sleep = sleep
        self._frame_bytes = frame_bytes
        self._frame_sec = frame_sec
        self._reprobe_sec = reprobe_sec
        self.current: Optional[str] = None  # the ALSA name being recorded, for logs and tests
        self.switches = 0
        self.losses = 0

    def run(self) -> None:
        while self._running():
            device = self._safe_resolve()
            if device is None:
                self._pace_silence(self._reprobe_sec)
                continue
            self._record(device)

    def _safe_resolve(self):
        try:
            return self._resolve()
        except Exception:  # a probe must never stop the microphone
            logger.exception("microphone probe failed")
            return None

    def _record(self, device) -> None:
        alsa = device.alsa
        try:
            stream = self._open(alsa)
        except Exception as exc:
            logger.warning(f"Could not open microphone {alsa}: {exc}")
            self._pace_silence(self._reprobe_sec)
            return
        if self.current != alsa:
            self.switches += 1
            logger.info(f"Microphone: {getattr(device, 'name', alsa)} ({alsa})")
        self.current = alsa
        recheck_at = self._clock() + self._reprobe_sec
        try:
            while self._running():
                pcm = stream.read(self._frame_bytes)
                if len(pcm) < self._frame_bytes:
                    self.losses += 1
                    logger.warning(f"Microphone {alsa} stopped delivering audio; looking again")
                    self.current = None
                    return
                self._publish(self._frame_for(pcm))
                if self._clock() >= recheck_at:
                    recheck_at = self._clock() + self._reprobe_sec
                    better = self._safe_resolve()
                    if better is None or better.alsa != alsa:
                        logger.info(f"Microphone choice changed from {alsa}; switching")
                        self.current = None
                        return
        finally:
            stream.close()

    def _pace_silence(self, seconds: float) -> None:
        """Publish ``frame_for(None)`` every frame for ``seconds``: silence, or the phone's frames."""
        end = self._clock() + seconds
        next_at = self._clock()
        while self._running() and self._clock() < end:
            self._publish(self._frame_for(None))
            next_at += self._frame_sec
            delay = next_at - self._clock()
            if delay > 0:
                self._sleep(delay)
            else:
                next_at = self._clock()  # fell behind: do not burst to catch up
