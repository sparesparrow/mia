"""What MIA tells the driver unasked: alerts about the Pi, its audio and the car link, and setup hints (ADR-0031).

``VoiceAlerts`` is pure: it is given ``Facts`` every few seconds and answers with machine commands, a ``Notice``
(alert or hint) or a ``SafetyWarning``. Every condition has hysteresis, so a reading on the edge does not chatter,
and a repeat interval, so a lasting problem is said again but not every cycle. ``collect_facts`` reads the facts on
the Pi; ``run`` is the loop the voice router starts in a thread (``VOICE_ALERTS=0`` turns it off, ``VOICE_HINTS=0``
keeps the alerts and drops the hints).

Car warnings: the phone raises them from its own OBD data while its voice console is connected (REQ-VOICE-019);
the Pi raises the same four, with the phone's limits, only while no console is connected, so the driver never hears
one twice and still hears it without the phone. Only real car data counts: a simulated source never warns unless
``VOICE_ALERTS_SIMULATED=1`` (for the bench).
"""

from __future__ import annotations

import logging
import os
import shutil
import subprocess
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence

try:
    from services.voice_fsm.types import Notice, SafetyWarning
except ImportError:  # pragma: no cover - run as a script from services/
    from voice_fsm.types import Notice, SafetyWarning  # type: ignore

logger = logging.getLogger("mia.voice_alerts")

# The Pi 4 firmware starts throttling at 80 °C (85 °C hard limit).
PI_HOT_C, PI_COOL_C = 80.0, 72.0
DISK_LOW_MB, DISK_OK_MB = 500.0, 800.0
CAR_FRESH_SEC = 30.0

# Repeat intervals while a problem lasts.
REPEAT_PI_SEC = 600.0
REPEAT_DISK_SEC = 3600.0
REPEAT_WARNING_SEC = 300.0

# Hints: when, at the earliest, after the router started, and how far apart.
HINT_GAP_SEC = 45.0
HINT_PAIR_AFTER_SEC = 60.0
HINT_MIC_AFTER_SEC = 90.0
HINT_CAR_AFTER_SEC = 120.0
TIP_FIRST_SEC = 300.0
TIP_EVERY_SEC = 1800.0
TIPS = ("hint.tip_status", "hint.tip_speaker", "hint.tip_quiet")

# The phone's limits (``WarningText.kt``, ``safety.py``) with a clear level each, so a reading on the edge
# does not warn again and again: (key, signal, raise when, clear when).
CAR_LIMITS = (
    ("warning.coolant_high", "coolant_temp_c", lambda v: v > 105.0, lambda v: v < 100.0),
    ("warning.battery_low", "battery_voltage", lambda v: v < 11.5, lambda v: v > 12.0),
    ("warning.battery_high", "battery_voltage", lambda v: v > 14.8, lambda v: v < 14.5),
    ("warning.rpm_high", "engine_rpm", lambda v: v > 6000.0, lambda v: v < 5500.0),
)


@dataclass(frozen=True)
class Car:
    """The newest real car reading, given only while it is fresh."""

    signals: Mapping[str, Any] = field(default_factory=dict, hash=False)

    def value(self, name: str) -> Optional[float]:
        value = self.signals.get(name)
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return None
        return float(value)

    @property
    def ignition(self) -> Optional[bool]:
        value = self.signals.get("ignition")
        return value if isinstance(value, bool) else None

    @property
    def engine_running(self) -> bool:
        rpm = self.value("engine_rpm")
        return rpm is not None and rpm > 0

    @property
    def parked(self) -> bool:
        return self.ignition is False or not self.engine_running


@dataclass(frozen=True)
class Facts:
    pi_temp_c: Optional[float] = None
    undervoltage: Optional[bool] = None
    disk_free_mb: Optional[float] = None
    output_kind: str = "none"
    output_name: str = ""
    local_mic: bool = False
    phone_console: bool = False
    car: Optional[Car] = None


class _Latch:
    """On above one level, off below another; says when it turns on and every ``repeat`` seconds while on."""

    def __init__(self, repeat: float) -> None:
        self.on = False
        self.repeat = repeat
        self.last = None  # type: Optional[float]

    def update(self, raise_now: bool, clear_now: bool, now: float) -> Optional[str]:
        if not self.on and raise_now:
            self.on, self.last = True, now
            return "raised"
        if self.on and clear_now:
            self.on, self.last = False, None
            return "cleared"
        if self.on and self.last is not None and now - self.last >= self.repeat:
            self.last = now
            return "repeat"
        return None


class VoiceAlerts:
    def __init__(self, started: float, hints: bool = True) -> None:
        self.started = started
        self.hints = hints
        self._hot = _Latch(REPEAT_PI_SEC)
        self._power = _Latch(REPEAT_PI_SEC)
        self._disk = _Latch(REPEAT_DISK_SEC)
        self._warnings = {key: _Latch(REPEAT_WARNING_SEC) for key, *_ in CAR_LIMITS}
        self._output = None  # type: Optional[tuple]
        self._output_seen = None  # type: Optional[tuple]  # a change is believed when seen twice in a row
        self._car_seen = False
        self._car_absent = 0
        self._car_lost_said = False
        self._said = set()  # hints said once per run
        self._last_hint = None  # type: Optional[float]
        self._tips_said = 0
        self._last_tip = None  # type: Optional[float]

    def observe(self, facts: Facts, now: float) -> List[Any]:
        out: List[Any] = []
        self._pi(facts, now, out)
        self._audio(facts, out)
        self._car_link(facts, out)
        self._car_warnings(facts, now, out)
        if self.hints:
            self._hint(facts, now, out)
        return out

    # ── Alerts ────────────────────────────────────────────────────────────

    def _pi(self, facts: Facts, now: float, out: List[Any]) -> None:
        if facts.pi_temp_c is not None:
            change = self._hot.update(facts.pi_temp_c >= PI_HOT_C, facts.pi_temp_c < PI_COOL_C, now)
            if change in ("raised", "repeat"):
                out.append(Notice("alert.pi_hot", {"value": int(round(facts.pi_temp_c))}))
            elif change == "cleared":
                out.append(Notice("alert.pi_cool"))
        if facts.undervoltage is not None:
            if self._power.update(facts.undervoltage, not facts.undervoltage, now) in ("raised", "repeat"):
                out.append(Notice("alert.undervoltage"))
        if facts.disk_free_mb is not None:
            change = self._disk.update(facts.disk_free_mb < DISK_LOW_MB, facts.disk_free_mb > DISK_OK_MB, now)
            if change in ("raised", "repeat"):
                out.append(Notice("alert.disk_low", {"value": int(facts.disk_free_mb)}))

    def _audio(self, facts: Facts, out: List[Any]) -> None:
        current = (facts.output_kind, facts.output_name)
        if self._output is None:
            self._output = current  # the ready hint says where MIA starts
            return
        if current == self._output:
            self._output_seen = None
            return
        if current != self._output_seen:  # seen once: wait for the next look before believing it
            self._output_seen = current
            return
        before, self._output, self._output_seen = self._output, current, None
        kind, name = current
        if kind == "bluetooth":
            out.append(Notice("alert.speaker_connected", {"name": name}))
        elif before[0] == "bluetooth" and kind not in ("none", "phone"):
            out.append(Notice("alert.speaker_lost", {"name": before[1], "output": kind}))

    def _car_link(self, facts: Facts, out: List[Any]) -> None:
        if facts.car is not None:
            self._car_absent = 0
            if self._car_lost_said:
                out.append(Notice("alert.car_back"))
                self._car_lost_said = False
            self._car_seen = True
            return
        self._car_absent += 1
        if self._car_seen and not self._car_lost_said and self._car_absent == 2:
            out.append(Notice("alert.car_lost"))
            self._car_lost_said = True

    def _car_warnings(self, facts: Facts, now: float, out: List[Any]) -> None:
        car = facts.car
        if car is None or car.ignition is False:
            return
        for key, signal, raise_when, clear_when in CAR_LIMITS:
            value = car.value(signal)
            if value is None:
                continue
            change = self._warnings[key].update(raise_when(value), clear_when(value), now)
            # The phone warns while its console is connected; the latch still follows, so no second warning
            # comes when the phone leaves in the middle of the same problem.
            if change in ("raised", "repeat") and not facts.phone_console:
                out.append(SafetyWarning(key, {"value": value, "moving": car.engine_running}))

    # ── Hints ─────────────────────────────────────────────────────────────

    def _hint(self, facts: Facts, now: float, out: List[Any]) -> None:
        if self._last_hint is not None and now - self._last_hint < HINT_GAP_SEC:
            return
        hint = self._next_hint(facts, now - self.started, now)
        if hint is not None:
            self._last_hint = now
            out.append(hint)

    def _once(self, key: str, params: Optional[Dict[str, Any]] = None) -> Optional[Notice]:
        if key in self._said:
            return None
        self._said.add(key)
        return Notice(key, params or {}, hint=True)

    def _next_hint(self, facts: Facts, age: float, now: float) -> Optional[Notice]:
        kind = facts.output_kind
        if "ready" not in self._said and kind != "none":
            self._said.add("ready")
            if kind == "bluetooth":
                return Notice("hint.ready_named", {"name": facts.output_name}, hint=True)
            return Notice("hint.ready", {"output": kind}, hint=True)
        if age >= HINT_PAIR_AFTER_SEC and kind in ("jack", "hdmi"):
            hint = self._once("hint.pair_speaker")
            if hint:
                return hint
        if age >= HINT_MIC_AFTER_SEC and not facts.local_mic and not facts.phone_console:
            hint = self._once("hint.phone_mic")
            if hint:
                return hint
        if age >= HINT_CAR_AFTER_SEC and not self._car_seen:
            hint = self._once("hint.car_adapter")
            if hint:
                return hint
        # Feature tips only while the car is known to stand still with the engine off or idle-free.
        if facts.car is None or not facts.car.parked or self._tips_said >= len(TIPS):
            return None
        due = TIP_FIRST_SEC if self._last_tip is None else TIP_EVERY_SEC
        since = age if self._last_tip is None else now - self._last_tip
        if since < due:
            return None
        tip = TIPS[self._tips_said]
        self._tips_said += 1
        self._last_tip = now
        return Notice(tip, hint=True)


# ── Facts on the Pi ───────────────────────────────────────────────────────


def read_pi_temp(path: str = "/sys/class/thermal/thermal_zone0/temp") -> Optional[float]:
    try:
        with open(path, encoding="ascii") as f:
            return int(f.read().strip()) / 1000.0
    except (OSError, ValueError):
        return None


def parse_throttled(text: str) -> Optional[bool]:
    """``throttled=0x50005`` → whether the Pi is under-voltage right now (bit 0)."""
    if not text or "=" not in text:
        return None
    try:
        return bool(int(text.strip().split("=", 1)[1], 16) & 0x1)
    except ValueError:
        return None


def read_undervoltage(run: Callable[[Sequence[str]], Optional[str]]) -> Optional[bool]:
    return parse_throttled(run(["vcgencmd", "get_throttled"]) or "")


def read_disk_free_mb(path: str = "/") -> Optional[float]:
    try:
        return shutil.disk_usage(path).free / (1024 * 1024)
    except OSError:
        return None


def car_from_envelope(body: Optional[Mapping[str, Any]], now: datetime, simulated_ok: bool = False) -> Optional[Car]:
    """The car reading in a ``/telemetry/cycle1`` answer, when it is real and fresh."""
    if not body or not body.get("available"):
        return None
    envelope = body.get("telemetry") or {}
    source = str(envelope.get("source", ""))
    if not simulated_ok and (not source or source.lower().startswith("sim")):
        return None
    try:
        stamp = datetime.fromisoformat(str(envelope.get("timestamp", "")).replace("Z", "+00:00"))
    except ValueError:
        return None
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=timezone.utc)
    if abs((now - stamp).total_seconds()) > CAR_FRESH_SEC:
        return None
    signals = {
        name: (signal or {}).get("value")
        for name, signal in (envelope.get("signals") or {}).items()
        if isinstance(signal, Mapping)
    }
    return Car(signals)


def _run(cmd: Sequence[str]) -> Optional[str]:
    try:
        result = subprocess.run(list(cmd), capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return None
    return result.stdout if result.returncode == 0 else None


def collect_facts(
    router,
    fetch_car: Callable[[], Optional[Mapping[str, Any]]],
    console_alive: Callable[[], bool],
    run: Callable[[Sequence[str]], Optional[str]] = _run,
) -> Facts:
    """Everything ``VoiceAlerts`` needs, read on the Pi. A source that fails gives ``None``, never an alert."""
    try:
        output = router.output()
        kind, name = output.kind, output.name or ""
        local_mic = router.input() is not None
    except Exception:  # a probe must never stop the loop
        logger.exception("audio probe failed")
        kind, name, local_mic = "none", "", False
    try:
        body = fetch_car()
    except Exception:
        body = None
    simulated_ok = os.environ.get("VOICE_ALERTS_SIMULATED", "0") == "1"
    return Facts(
        pi_temp_c=read_pi_temp(),
        undervoltage=read_undervoltage(run),
        disk_free_mb=read_disk_free_mb(),
        output_kind=kind,
        output_name=name,
        local_mic=local_mic,
        phone_console=console_alive(),
        car=car_from_envelope(body, datetime.now(timezone.utc), simulated_ok),
    )


def run(
    emit: Callable[[Any], None],
    collect: Callable[[], Facts],
    running: Callable[[], bool],
    interval: float = 10.0,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
    hints: Optional[bool] = None,
) -> None:
    """Look every ``interval`` seconds and hand each command to ``emit`` (the router's queue)."""
    if hints is None:
        hints = os.environ.get("VOICE_HINTS", "1") != "0"
    engine = VoiceAlerts(clock(), hints=hints)
    while running():
        try:
            for command in engine.observe(collect(), clock()):
                emit(command)
        except Exception:
            logger.exception("voice alerts cycle failed")
        sleep(interval)
