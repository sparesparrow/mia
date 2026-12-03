"""Pair, connect and keep connected the Bluetooth speakers and headsets MIA talks through (ADR-0031, REQ-VOICE-047).

The Pi initiates everything, so it never has to be discoverable: the driver puts the speaker in pairing mode and asks
MIA to pair (voice, app or ``POST /audio/bluetooth/pair``). ``pair_nearest`` scans, picks the strongest audio device
that offers a speaker or headset role, pairs it with the Just Works agent, trusts it and connects it. A phone or a
computer that only offers an audio gateway or an audio source is never taken for a speaker.

``watch`` runs as ``mia-bt-audio.service``: every ``interval`` seconds it powers the adapter on if needed and
connects every paired, trusted audio device that is not connected, with a per-device back-off, so a speaker that is
switched on after the engine is back within one interval. It never pairs anything by itself.

All BlueZ access goes through ``bluetoothctl`` behind an injected runner, so the parsing and the decisions are tested
without a radio.
"""

from __future__ import annotations

import logging
import re
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from typing import Callable, Dict, List, Optional, Sequence

logger = logging.getLogger("mia.bt_audio")

# Roles a device offers that make it something MIA can talk through or listen to.
_AUDIO_ROLE = re.compile(r"^\s*UUID: (Audio Sink|Handsfree|Headset)\s+\(", re.MULTILINE)
_ADDRESS = re.compile(r"^(?:[0-9A-F]{2}:){5}[0-9A-F]{2}$")
_DEVICE_LINE = re.compile(r"Device ((?:[0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}) ?(.*)$")
_FIELD = re.compile(r"^\s*(Name|Alias|Paired|Bonded|Trusted|Connected|Icon|RSSI): (.*)$", re.MULTILINE)

_ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]|\x01|\x02")

Runner = Callable[[Sequence[str], float], Optional[str]]


def plain(text: Optional[str]) -> str:
    """bluetoothctl output without colour codes or readline markers."""
    return _ANSI.sub("", text or "")


def run_bluetoothctl(args: Sequence[str], timeout: float) -> Optional[str]:
    """stdout of ``bluetoothctl args``; None when it is missing or hangs. A failed command still returns output."""
    try:
        done = subprocess.run(["bluetoothctl", *args], capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.SubprocessError):
        return None
    return (done.stdout or "") + (done.stderr or "")


@dataclass
class BtDevice:
    address: str
    name: str
    paired: bool = False
    trusted: bool = False
    connected: bool = False
    audio: bool = False
    icon: str = ""
    rssi: Optional[int] = None

    def as_dict(self) -> Dict[str, object]:
        return {
            "address": self.address,
            "name": self.name,
            "paired": self.paired,
            "trusted": self.trusted,
            "connected": self.connected,
            "audio": self.audio,
            "icon": self.icon,
        }


def valid_address(address: str) -> bool:
    return bool(_ADDRESS.match(address or ""))


def parse_devices(text: str) -> Dict[str, str]:
    """``{address: name}`` from ``bluetoothctl devices`` or the ``[NEW] Device`` lines of a scan."""
    found: Dict[str, str] = {}
    for line in plain(text).splitlines():
        match = _DEVICE_LINE.search(line)
        if match:
            address = match.group(1).upper()
            found[address] = match.group(2).strip() or found.get(address, address)
    return found


def parse_info(address: str, text: str) -> BtDevice:
    text = plain(text)
    fields = {key: value.strip() for key, value in _FIELD.findall(text or "")}
    rssi = None
    if "RSSI" in fields:
        # "0xffffffc4 (-60)" on BlueZ 5.6x+, a plain "-60" on older ones.
        match = re.search(r"\((-?\d+)\)", fields["RSSI"]) or re.search(r"^(-?\d+)$", fields["RSSI"])
        rssi = int(match.group(1)) if match else None
    return BtDevice(
        address=address,
        name=fields.get("Alias") or fields.get("Name") or address,
        paired=fields.get("Paired") == "yes" or fields.get("Bonded") == "yes",
        trusted=fields.get("Trusted") == "yes",
        connected=fields.get("Connected") == "yes",
        audio=bool(_AUDIO_ROLE.search(text or "")),
        icon=fields.get("Icon", ""),
        rssi=rssi,
    )


def succeeded(output: Optional[str], word: str) -> bool:
    """bluetoothctl prints "Pairing successful", "trust succeeded", "Connection successful" or "already"."""
    text = plain(output).lower()
    return f"{word} successful" in text or f"{word} succeeded" in text or "already" in text


class BluetoothAudio:
    def __init__(self, run: Runner = run_bluetoothctl, clock: Callable[[], float] = time.monotonic) -> None:
        self._run = run
        self._clock = clock
        self._backoff: Dict[str, float] = {}
        self._failures: Dict[str, int] = {}

    # ── Reading ─────────────────────────────────────────────────────────────

    def info(self, address: str) -> BtDevice:
        return parse_info(address, self._run(["info", address], 5) or "")

    def paired_audio(self) -> List[BtDevice]:
        names = parse_devices(self._run(["devices", "Paired"], 5) or "")
        devices = [self.info(address) for address in names]
        return [d for d in devices if d.audio]

    def powered(self) -> bool:
        return "Powered: yes" in (self._run(["show"], 5) or "")

    # ── Pairing ─────────────────────────────────────────────────────────────

    def scan_audio(self, seconds: int = 12) -> List[BtDevice]:
        """Audio devices seen during a scan of ``seconds``, strongest first, already paired ones left out."""
        output = self._run(["--timeout", str(seconds), "scan", "on"], seconds + 10) or ""
        addresses = set(parse_devices(output)) | set(parse_devices(self._run(["devices"], 5) or ""))
        found = []
        for address in addresses:
            device = self.info(address)
            if device.audio and not device.paired:
                found.append(device)
        found.sort(key=lambda d: d.rssi if d.rssi is not None else -999, reverse=True)
        return found

    def pair(self, address: str) -> Dict[str, object]:
        """Pair (Just Works), trust and connect ``address``; a structured result, never an exception."""
        if not valid_address(address):
            return {"status": "error", "message": "not a Bluetooth address"}
        device = self.info(address)
        if not device.audio:
            return {"status": "error", "message": f"{device.name} is not a speaker or headset"}
        if not device.paired and not succeeded(
            self._run(["--agent", "NoInputNoOutput", "pair", address], 40), "pairing"
        ):
            return {"status": "error", "message": f"pairing with {device.name} failed; is it in pairing mode?"}
        self._run(["trust", address], 10)
        if not succeeded(self._run(["connect", address], 20), "connection"):
            return {
                "status": "error",
                "message": f"paired with {device.name} but could not connect",
                "device": device.as_dict(),
            }
        connected = self.info(address)
        return {"status": "ok", "message": f"connected to {connected.name}", "device": connected.as_dict()}

    def pair_nearest(self, seconds: int = 12) -> Dict[str, object]:
        candidates = self.scan_audio(seconds)
        if not candidates:
            return {"status": "error", "message": "no speaker or headset in pairing mode was found"}
        return self.pair(candidates[0].address)

    def connect(self, address: str) -> bool:
        return valid_address(address) and succeeded(self._run(["connect", address], 20), "connection")

    # ── Watching ────────────────────────────────────────────────────────────

    def reconnect_once(self) -> List[str]:
        """Connect paired, trusted audio devices that are not connected; returns the addresses connected now."""
        if not self.powered():
            self._run(["power", "on"], 10)
        connected = []
        now = self._clock()
        for device in self.paired_audio():
            if device.connected or not device.trusted:
                continue
            if self._backoff.get(device.address, 0) > now:
                continue
            if self.connect(device.address):
                logger.info(f"Reconnected {device.name} ({device.address})")
                connected.append(device.address)
                self._failures.pop(device.address, None)
                self._backoff.pop(device.address, None)
            else:
                failures = self._failures.get(device.address, 0) + 1
                self._failures[device.address] = failures
                # A speaker that is switched off is tried again soon, then less often: 20 s doubling up to 5 min.
                self._backoff[device.address] = now + min(300.0, 20.0 * 2 ** (failures - 1))
        return connected

    def watch(self, interval: float = 20.0, running: Callable[[], bool] = lambda: True, sleep=time.sleep) -> None:
        while running():
            try:
                self.reconnect_once()
            except Exception:  # the watcher must outlive any one bad answer from BlueZ
                logger.exception("Bluetooth reconnect pass failed")
            sleep(interval)


class PairingJob:
    """One background pairing at a time, so the API and the voice router never block on a 30 s scan."""

    def __init__(self, bt: Optional[BluetoothAudio] = None, clock: Callable[[], float] = time.time) -> None:
        self._bt = bt or BluetoothAudio()
        self._clock = clock
        self._lock = threading.Lock()
        self._thread: Optional[threading.Thread] = None
        self.state: Dict[str, object] = {"state": "idle"}

    def start(self, address: Optional[str] = None, wait: bool = False) -> Dict[str, object]:
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return dict(self.state)
            if address is not None and not valid_address(address):
                return {"state": "failed", "message": "not a Bluetooth address"}
            self.state = {"state": "searching" if address is None else "pairing", "started": self._clock()}
            self._thread = threading.Thread(target=self._run, args=(address,), daemon=True)
            self._thread.start()
            thread = self._thread
        if wait:
            thread.join()
        return dict(self.state)

    def _run(self, address: Optional[str]) -> None:
        try:
            result = self._bt.pair(address) if address else self._bt.pair_nearest()
        except Exception as exc:  # pragma: no cover - pair() returns structured errors
            result = {"status": "error", "message": str(exc)}
        state = {
            "state": "connected" if result.get("status") == "ok" else "failed",
            "message": result.get("message", ""),
            "finished": self._clock(),
        }
        if "device" in result:
            state["device"] = result["device"]
        self.state = state


def main(argv: Sequence[str]) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [bt-audio] %(levelname)s %(message)s")
    command = argv[1] if len(argv) > 1 else "watch"
    bt = BluetoothAudio()
    if command == "watch":
        logger.info("Keeping trusted Bluetooth speakers and headsets connected")
        bt.watch()
        return 0
    if command == "pair":
        result = bt.pair(argv[2]) if len(argv) > 2 else bt.pair_nearest()
        print(result)
        return 0 if result.get("status") == "ok" else 1
    if command == "list":
        for device in bt.paired_audio():
            print(device.as_dict())
        return 0
    print("usage: bt_audio.py [watch | pair [ADDRESS] | list]", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
