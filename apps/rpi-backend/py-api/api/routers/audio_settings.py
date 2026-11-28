"""Where the microphone comes from and where replies are heard (ADR-0030, ADR-0021, ADR-0019, REQ-VOICE-030).

The Pi owns the choice: ``GET /audio/settings`` reports it with what this Pi can really do and what it is using
right now, ``PUT`` changes it (write scope, via the app-wide enforcement for non-GET requests). The choice lives in
``audio_settings.json`` in ``MIA_STATE_DIR``, a file of its own because the voice router rewrites
``voice_settings.json`` with only the fields it knows. ``services.audio_route`` turns the choice and the devices it
finds into the route TTS and capture really use, so the report and the sound always agree.

- ``mic_transport``: ``wifi`` (the phone's microphone, a USB microphone as the local fallback) or ``bluetooth`` (a
  Bluetooth headset or speakerphone microphone; available when BlueALSA runs, effective while one is connected).
- ``reply_output``: ``pi_speaker`` (the Pi's output: a Bluetooth speaker, else a USB card, else the headphone jack),
  ``phone_speaker`` (the phone speaks the replies while its voice console is connected, else the Pi does) or
  ``bluetooth_phone`` (still unavailable: a phone is not a Bluetooth speaker).

Bluetooth devices: ``GET /audio/bluetooth`` lists paired speakers and headsets and the last pairing; ``POST
/audio/bluetooth/pair`` starts pairing the nearest speaker or headset in pairing mode (or ``address``) in the
background and returns at once; ``POST /audio/bluetooth/connect`` connects a paired one.
"""

from __future__ import annotations

import json
import logging
import os
import tempfile
from typing import Any, Dict, Optional

from fastapi import APIRouter, HTTPException
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel
from services import audio_route
from services.audio_route import DEFAULT_SETTINGS, MIC_TRANSPORTS, REPLY_OUTPUTS, AudioRouter
from services.bt_audio import BluetoothAudio, PairingJob, valid_address

logger = logging.getLogger("mia.audio_settings")

router = APIRouter(prefix="/audio", tags=["Audio"])

FILE_NAME = audio_route.SETTINGS_FILE
DEFAULTS = dict(DEFAULT_SETTINGS)
ROUTER = AudioRouter()
BLUETOOTH = BluetoothAudio()
PAIRING = PairingJob(BLUETOOTH)


def settings_path():
    return audio_route.settings_path()


def bluetooth_audio_available() -> bool:
    """True only when BlueALSA, which carries A2DP and HFP audio for the Pi, answers."""
    return ROUTER.probe.snapshot().bluealsa_running


def capabilities() -> Dict[str, Any]:
    bt = bluetooth_audio_available()
    return {
        "bt_audio_available": bt,
        "mic_transport": {"wifi": True, "bluetooth": bt},
        "reply_output": {
            "pi_speaker": True,
            "bluetooth_phone": False,  # a phone is an audio gateway, not a speaker the Pi can play to
            "phone_speaker": True,  # effective only while the phone's voice console is connected
        },
    }


def load() -> Dict[str, str]:
    """The stored choice; a missing, damaged or unknown value gives the default."""
    return audio_route.load_settings(settings_path())


def save(values: Dict[str, str]) -> bool:
    path = settings_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, partial = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(json.dumps(values, indent=2) + "\n")
            os.replace(partial, path)
        except BaseException:
            os.unlink(partial)
            raise
    except OSError as exc:
        logger.warning("audio settings not saved: %s", exc)
        return False
    return True


def report() -> Dict[str, Any]:
    caps = capabilities()
    chosen = load()
    devices = ROUTER.probe.devices()
    output = ROUTER.output()
    local_input = ROUTER.input()
    # A stored choice this Pi cannot serve right now is reported, never silently followed.
    mic = (
        "bluetooth"
        if chosen["mic_transport"] == "bluetooth" and local_input is not None and local_input.kind == "bluetooth"
        else "wifi"
    )
    reply = "phone_speaker" if output.kind == "phone" else "pi_speaker"
    return {
        **chosen,
        "effective": {"mic_transport": mic, "reply_output": reply},
        "capabilities": caps,
        "route": {
            "output": output.as_dict(),
            "input": local_input.as_dict() if local_input is not None else None,
        },
        "devices": [d.as_dict() for d in devices],
        "pairing": dict(PAIRING.state),
    }


class AudioSettingsUpdate(BaseModel):
    mic_transport: Optional[str] = None
    reply_output: Optional[str] = None


class PairRequest(BaseModel):
    address: Optional[str] = None


class ConnectRequest(BaseModel):
    address: str


@router.get("/settings")
async def get_audio_settings() -> Dict[str, Any]:
    return await run_in_threadpool(report)


@router.put("/settings")
async def put_audio_settings(update: AudioSettingsUpdate) -> Dict[str, Any]:
    caps = await run_in_threadpool(capabilities)
    chosen = load()
    for field, allowed in (("mic_transport", MIC_TRANSPORTS), ("reply_output", REPLY_OUTPUTS)):
        value = getattr(update, field)
        if value is None:
            continue
        if value not in allowed:
            raise HTTPException(status_code=422, detail=f"unknown {field}: {value}")
        if not caps[field][value]:
            raise HTTPException(status_code=409, detail={"error": "unavailable", "field": field, "value": value})
        chosen[field] = value
    if not save(chosen):
        raise HTTPException(status_code=500, detail="settings not saved")
    ROUTER.probe.invalidate()
    return await run_in_threadpool(report)


@router.get("/bluetooth")
async def get_bluetooth() -> Dict[str, Any]:
    devices = await run_in_threadpool(BLUETOOTH.paired_audio)
    return {"devices": [d.as_dict() for d in devices], "pairing": dict(PAIRING.state)}


@router.post("/bluetooth/pair", status_code=202)
async def pair_bluetooth(request: Optional[PairRequest] = None) -> Dict[str, Any]:
    address = (request.address if request else None) or None
    if address is not None and not valid_address(address.upper()):
        raise HTTPException(status_code=422, detail="not a Bluetooth address")
    state = PAIRING.start(address.upper() if address else None)
    ROUTER.probe.invalidate()
    return {"status": "ok", "message": "looking for a speaker or headset in pairing mode", "pairing": state}


@router.post("/bluetooth/connect")
async def connect_bluetooth(request: ConnectRequest) -> Dict[str, Any]:
    address = request.address.upper()
    if not valid_address(address):
        raise HTTPException(status_code=422, detail="not a Bluetooth address")
    ok = await run_in_threadpool(BLUETOOTH.connect, address)
    ROUTER.probe.invalidate()
    if not ok:
        raise HTTPException(status_code=409, detail={"error": "not_connected", "address": address})
    return {"status": "ok", "message": f"connected {address}"}
