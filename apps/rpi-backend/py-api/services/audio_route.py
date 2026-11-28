"""Where MIA's voice is heard and which local microphone she hears (ADR-0030, REQ-VOICE-045, REQ-VOICE-046).

One module decides for the three processes that care, so they always agree: ``tts_service`` asks for the output
before every utterance, ``audio_capture`` asks for the local input every few seconds, and ``mia-api`` reports both
in ``GET /audio/settings``. Nothing here keeps a device open, so a speaker that is switched off, a USB card that is
pulled or a Bluetooth headset that walks away is simply not chosen the next time.

Devices come from three probes, each a short command whose output is parsed by a pure function:

- ``aplay -l`` and ``arecord -l``: ALSA cards. ``bcm2835 Headphones`` is the Pi's 3.5 mm jack (playback only; the
  Pi has no analogue microphone input), ``vc4hdmi`` is HDMI, any other card is a USB sound card or adapter, which
  is also how a jack-plugged microphone reaches the Pi.
- ``bluealsa-cli list-pcms``: Bluetooth audio carried by BlueALSA. ``a2dpsrc/sink`` is a speaker (A2DP, music
  quality), ``hfpag|hspag/sink`` and ``/source`` are a headset or speakerphone in a call profile (SCO, which also
  carries its microphone).
- ``bluetoothctl devices Connected``: the names of connected devices, for speech and the app.

The policy is pure (``choose_output``, ``choose_input``) and has no clock or subprocess, so it is unit tested.

Settings (``audio_settings.json`` in ``MIA_STATE_DIR``, owned by ``api/routers/audio_settings.py``):

- ``reply_output``: ``pi_speaker`` means the Pi's own output, chosen in ``AUDIO_OUTPUT_ORDER`` (default
  ``bluetooth,usb,jack,hdmi``); ``phone_speaker`` means the phone speaks MIA's replies while its voice console is
  connected (the API keeps ``voice-console.alive`` fresh in ``MIA_RUNTIME_DIR``), else the Pi's output.
- ``mic_transport``: ``wifi`` is the phone's microphone (ADR-0021) with a USB microphone as the local fallback;
  ``bluetooth`` is a Bluetooth headset or speakerphone microphone first, then USB. A Bluetooth microphone is only
  used when asked for, because opening it switches the device to its call profile and replies lose quality; while it
  is in use, replies go to the same device's call-profile output so the two never fight over the profile.

``AUDIO_OUTPUT_DEVICE`` (an ALSA name), when set, still wins over everything, as before this module existed.
"""

from __future__ import annotations

import json
import logging
import os
import re
import subprocess
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

logger = logging.getLogger("mia.audio_route")

PLAYBACK = "playback"
CAPTURE = "capture"

BLUETOOTH = "bluetooth"
USB = "usb"
JACK = "jack"
HDMI = "hdmi"
PHONE = "phone"
FIXED = "fixed"
NONE = "none"

A2DP = "a2dp"
SCO = "sco"

DEFAULT_OUTPUT_ORDER = (BLUETOOTH, USB, JACK, HDMI)
OUTPUT_KINDS = frozenset(DEFAULT_OUTPUT_ORDER)

SETTINGS_FILE = "audio_settings.json"
DEFAULT_STATE_DIR = "/var/lib/mia"
DEFAULT_RUNTIME_DIR = "/run/mia"
CONSOLE_ALIVE_FILE = "voice-console.alive"
CONSOLE_ALIVE_SEC = 5.0

MIC_TRANSPORTS = ("wifi", "bluetooth")
REPLY_OUTPUTS = ("pi_speaker", "bluetooth_phone", "phone_speaker")
DEFAULT_SETTINGS = {"mic_transport": "wifi", "reply_output": "pi_speaker"}

# What the driver hears the output called.
SPOKEN_KIND = {
    BLUETOOTH: "Bluetooth speaker",
    USB: "USB speaker",
    JACK: "headphone jack",
    HDMI: "HDMI audio",
    PHONE: "phone speaker",
    FIXED: "configured speaker",
    NONE: "no speaker",
}


@dataclass(frozen=True)
class Device:
    """One place audio can go to or come from."""

    kind: str  # bluetooth | usb | jack | hdmi
    direction: str  # playback | capture
    alsa: str  # the ALSA PCM name aplay/arecord open
    name: str
    profile: Optional[str] = None  # a2dp | sco for Bluetooth
    address: Optional[str] = None  # Bluetooth address

    def as_dict(self) -> Dict[str, Optional[str]]:
        return {
            "kind": self.kind,
            "direction": self.direction,
            "name": self.name,
            "profile": self.profile,
            "address": self.address,
            "alsa": self.alsa,
        }


@dataclass(frozen=True)
class Route:
    """The decision: where audio goes now and why."""

    kind: str  # bluetooth | usb | jack | hdmi | phone | fixed | none
    alsa: Optional[str] = None
    name: str = ""
    profile: Optional[str] = None
    address: Optional[str] = None
    reason: str = ""

    @property
    def spoken(self) -> str:
        """How MIA says it: "Bluetooth speaker JBL Flip", "headphone jack"."""
        base = SPOKEN_KIND.get(self.kind, self.kind)
        if self.kind == BLUETOOTH and self.name and self.name != self.address:
            return f"{base} {self.name}"
        return base

    def as_dict(self) -> Dict[str, Optional[str]]:
        return {
            "kind": self.kind,
            "name": self.name,
            "profile": self.profile,
            "address": self.address,
            "alsa": self.alsa,
            "reason": self.reason,
            "spoken": self.spoken,
        }

    @staticmethod
    def of(device: Device, reason: str) -> "Route":
        return Route(device.kind, device.alsa, device.name, device.profile, device.address, reason)


# ── Parsers (pure) ──────────────────────────────────────────────────────────

_CARD_LINE = re.compile(r"^card (\d+): (\S+) \[(.*?)\], device (\d+): (.*?) \[(.*?)\]")


def card_kind(card_id: str, card_name: str) -> Optional[str]:
    """``jack``, ``hdmi`` or ``usb`` for an ALSA card; None for cards that are not real outputs (loopback)."""
    lowered = f"{card_id} {card_name}".lower()
    if "loopback" in lowered or "dummy" in lowered:
        return None
    if "headphones" in lowered and "bcm2835" in lowered:
        return JACK
    if "hdmi" in lowered:
        return HDMI
    if "bcm2835" in lowered:  # other on-board bcm2835 nodes are not speakers
        return None
    return USB


def parse_alsa_cards(text: str, direction: str) -> List[Device]:
    """Devices from ``aplay -l`` (playback) or ``arecord -l`` (capture)."""
    devices: List[Device] = []
    for line in text.splitlines():
        match = _CARD_LINE.match(line.strip())
        if not match:
            continue
        _, card_id, card_name, dev, _, _ = match.groups()
        kind = card_kind(card_id, card_name)
        if kind is None or (direction == CAPTURE and kind in (JACK, HDMI)):
            continue
        devices.append(Device(kind, direction, f"plughw:CARD={card_id},DEV={dev}", card_name))
    return devices


_PCM_PATH = re.compile(
    r"/org/bluealsa/hci\d+/dev_((?:[0-9A-Fa-f]{2}_){5}[0-9A-Fa-f]{2})/(a2dpsrc|hfpag|hspag)/(sink|source)\b"
)


def parse_bluealsa_pcms(text: str, names: Optional[Mapping[str, str]] = None) -> List[Device]:
    """Devices from ``bluealsa-cli list-pcms``.

    ``a2dpsrc/sink`` plays to a speaker; ``hfpag|hspag`` carry a call profile both ways (``sink`` plays,
    ``source`` records). The Pi is never an A2DP sink here, so no phone can push music into the car this way.
    """
    names = names or {}
    devices: List[Device] = []
    seen = set()
    for match in _PCM_PATH.finditer(text):
        address = match.group(1).replace("_", ":").upper()
        transport, end = match.group(2), match.group(3)
        profile = A2DP if transport == "a2dpsrc" else SCO
        direction = PLAYBACK if end == "sink" else CAPTURE
        if profile == A2DP and direction == CAPTURE:
            continue
        key = (address, profile, direction)
        if key in seen:  # HFP and HSP of one device are the same SCO link
            continue
        seen.add(key)
        devices.append(
            Device(
                BLUETOOTH,
                direction,
                f"bluealsa:DEV={address},PROFILE={profile}",
                names.get(address, address),
                profile,
                address,
            )
        )
    return devices


_DEVICE_LINE = re.compile(r"^Device ((?:[0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}) (.+)$")


def parse_bluetooth_names(text: str) -> Dict[str, str]:
    """``{address: name}`` from ``bluetoothctl devices``."""
    names: Dict[str, str] = {}
    for line in text.splitlines():
        match = _DEVICE_LINE.match(line.strip())
        if match:
            names[match.group(1).upper()] = match.group(2).strip()
    return names


# ── Settings ────────────────────────────────────────────────────────────────


def state_dir() -> Path:
    return Path(os.environ.get("MIA_STATE_DIR", DEFAULT_STATE_DIR))


def runtime_dir() -> Path:
    return Path(os.environ.get("MIA_RUNTIME_DIR", DEFAULT_RUNTIME_DIR))


def settings_path() -> Path:
    return state_dir() / SETTINGS_FILE


def load_settings(path: Optional[Path] = None) -> Dict[str, str]:
    """The stored choice; a missing, damaged or unknown value gives the default."""
    values = dict(DEFAULT_SETTINGS)
    try:
        data = json.loads((path or settings_path()).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return values
    except (OSError, ValueError) as exc:
        logger.warning("audio settings unreadable, using defaults: %s", exc)
        return values
    if isinstance(data, dict):
        if data.get("mic_transport") in MIC_TRANSPORTS:
            values["mic_transport"] = data["mic_transport"]
        if data.get("reply_output") in REPLY_OUTPUTS:
            values["reply_output"] = data["reply_output"]
    return values


def console_alive(now: Optional[float] = None, path: Optional[Path] = None, max_age: float = CONSOLE_ALIVE_SEC) -> bool:
    """True while a phone voice console is connected (the API touches the file every few seconds)."""
    target = path or (runtime_dir() / CONSOLE_ALIVE_FILE)
    try:
        mtime = target.stat().st_mtime
    except OSError:
        return False
    return (time.time() if now is None else now) - mtime <= max_age


def touch_console_alive(path: Optional[Path] = None) -> None:
    """Mark a phone voice console as connected now; a failure (no runtime directory) is only logged."""
    target = path or (runtime_dir() / CONSOLE_ALIVE_FILE)
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.touch()
    except OSError as exc:
        logger.debug("console heartbeat not written: %s", exc)


def output_order(value: Optional[str] = None) -> Tuple[str, ...]:
    """``AUDIO_OUTPUT_ORDER`` as kinds; unknown names are skipped, an empty result is the default."""
    raw = os.environ.get("AUDIO_OUTPUT_ORDER", "") if value is None else value
    kinds = tuple(k for k in (p.strip().lower() for p in raw.split(",")) if k in OUTPUT_KINDS)
    return kinds or DEFAULT_OUTPUT_ORDER


# ── Policy (pure) ───────────────────────────────────────────────────────────


def bluetooth_mic(devices: Iterable[Device]) -> Optional[Device]:
    return next((d for d in devices if d.kind == BLUETOOTH and d.direction == CAPTURE), None)


def choose_output(
    devices: Sequence[Device],
    settings: Mapping[str, str],
    phone_console: bool = False,
    order: Sequence[str] = DEFAULT_OUTPUT_ORDER,
    exclude: Iterable[str] = (),
    fixed: Optional[str] = None,
) -> Route:
    """Where the next utterance is played.

    ``exclude`` holds ALSA names that just failed, so a retry takes the next one down the order.
    """
    excluded = set(exclude)
    if fixed and fixed not in excluded:
        return Route(FIXED, fixed, fixed, reason="AUDIO_OUTPUT_DEVICE")
    if settings.get("reply_output") == "phone_speaker" and phone_console:
        return Route(PHONE, None, "phone", reason="phone_speaker chosen and the phone console is connected")
    playable = [d for d in devices if d.direction == PLAYBACK and d.alsa not in excluded]
    mic = bluetooth_mic(devices) if settings.get("mic_transport") == "bluetooth" else None
    for kind in order:
        candidates = [d for d in playable if d.kind == kind]
        if not candidates:
            continue
        if kind == BLUETOOTH:
            if mic is not None:
                # The microphone holds the call profile, so the same device's call-profile output is used.
                same = [d for d in candidates if d.address == mic.address and d.profile == SCO]
                if same:
                    return Route.of(same[0], "Bluetooth microphone in use: call profile")
            music = [d for d in candidates if d.profile == A2DP]
            chosen = (music or candidates)[0]
            return Route.of(chosen, "first Bluetooth speaker")
        return Route.of(candidates[0], f"first {kind} output in AUDIO_OUTPUT_ORDER")
    if settings.get("reply_output") == "phone_speaker":
        return Route(NONE, reason="phone_speaker chosen but no phone console is connected and the Pi has no output")
    return Route(NONE, reason="no playback device")


def choose_input(
    devices: Sequence[Device], settings: Mapping[str, str], exclude: Iterable[str] = ()
) -> Optional[Device]:
    """The local microphone to record, or None (then only the phone, or silence, is heard).

    The phone's microphone is not a device here: ``MicSource`` prefers it whenever it streams (ADR-0021).
    """
    excluded = set(exclude)
    capture = [d for d in devices if d.direction == CAPTURE and d.alsa not in excluded]
    if settings.get("mic_transport") == "bluetooth":
        bt = [d for d in capture if d.kind == BLUETOOTH]
        if bt:
            return bt[0]
    usb = [d for d in capture if d.kind == USB]
    return usb[0] if usb else None


# ── Probes ──────────────────────────────────────────────────────────────────


Runner = Callable[[Sequence[str]], Optional[str]]


def run_command(cmd: Sequence[str], timeout: float = 3.0) -> Optional[str]:
    """stdout of ``cmd``, or None when it is missing, fails or hangs."""
    try:
        done = subprocess.run(list(cmd), capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout if done.returncode == 0 else None


@dataclass
class Snapshot:
    devices: List[Device] = field(default_factory=list)
    bluealsa_running: bool = False


class AudioProbe:
    """Probes devices at most once per ``ttl`` seconds; thread-safe, injected runner and clock for tests."""

    def __init__(self, run: Runner = run_command, clock: Callable[[], float] = time.monotonic, ttl: float = 3.0):
        self._run = run
        self._clock = clock
        self._ttl = ttl
        self._lock = threading.Lock()
        self._at: Optional[float] = None
        self._snapshot = Snapshot()

    def invalidate(self) -> None:
        with self._lock:
            self._at = None

    def snapshot(self) -> Snapshot:
        with self._lock:
            now = self._clock()
            if self._at is None or now - self._at >= self._ttl:
                self._snapshot = self._probe()
                self._at = now
            return self._snapshot

    def devices(self) -> List[Device]:
        return list(self.snapshot().devices)

    def _probe(self) -> Snapshot:
        devices: List[Device] = []
        devices += parse_alsa_cards(self._run(["aplay", "-l"]) or "", PLAYBACK)
        devices += parse_alsa_cards(self._run(["arecord", "-l"]) or "", CAPTURE)
        pcms = self._run(["bluealsa-cli", "list-pcms"])
        running = pcms is not None
        if pcms:
            names = parse_bluetooth_names(self._run(["bluetoothctl", "devices", "Connected"]) or "")
            devices += parse_bluealsa_pcms(pcms, names)
        return Snapshot(devices, running)


class AudioRouter:
    """The probe plus the settings file and the console heartbeat: what the services actually call."""

    def __init__(
        self,
        probe: Optional[AudioProbe] = None,
        settings_loader: Callable[[], Dict[str, str]] = load_settings,
        console: Callable[[], bool] = console_alive,
    ):
        self.probe = probe or AudioProbe()
        self._settings = settings_loader
        self._console = console

    def output(self, exclude: Iterable[str] = ()) -> Route:
        return choose_output(
            self.probe.devices(),
            self._settings(),
            phone_console=self._console(),
            order=output_order(),
            exclude=exclude,
            fixed=os.environ.get("AUDIO_OUTPUT_DEVICE") or None,
        )

    def input(self, exclude: Iterable[str] = ()) -> Optional[Device]:
        return choose_input(self.probe.devices(), self._settings(), exclude=exclude)
