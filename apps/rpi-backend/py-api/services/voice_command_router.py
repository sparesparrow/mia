"""
MIA Voice Command Router — maps spoken commands to API actions.

Subscribes to ZMQ 'mia/voice/transcript', interprets the user's intent,
calls the appropriate FastAPI endpoint, and publishes the spoken response
to 'mia/voice/response' for the TTS service.

This is the "brain" of the voice pipeline — it decides what the driver
meant and what to do about it.

Environment variables:
  API_BASE_URL        — FastAPI base URL (default: http://localhost:8000)
  ZMQ_TRANSCRIPT_PORT — SUB port for transcripts (default: 5560)
  ZMQ_PUB_PORT        — PUB port for voice responses (default: 5561)
  VOICE_FSM           — "1" hands decisions to the voice state machine (ADR-0011, ADR-0012);
                        default "0" keeps the confirmation loop below
  ZMQ_WAKE_PORT       — SUB port for wake events, FSM mode only (default: 5559)
  ZMQ_SPEAKING_PORT   — SUB port for TTS speaking events, FSM mode only (default: 5563)
  VOICE_WINDOW_SEC    — confirmation window in FSM mode (default: 5)
  VOICE_CONSOLE_PORT  — loopback ROUTER socket the API relays /ws/voice to, FSM mode only (default: 5565, ADR-0020)
"""

import os
import sys
import json
import time
import signal
import queue
import threading
import logging
import re
from datetime import datetime
from typing import Optional, Dict, Any, List, Tuple

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [voice-router] %(levelname)s %(message)s"
)
logger = logging.getLogger(__name__)

# ── Configuration ──────────────────────────────────────────────────────────
API_BASE_URL = os.environ.get("API_BASE_URL", "http://localhost:8000")
ZMQ_TRANSCRIPT_PORT = int(os.environ.get("ZMQ_TRANSCRIPT_PORT", "5560"))
ZMQ_PUB_PORT = int(os.environ.get("ZMQ_PUB_PORT", "5561"))
ZMQ_WAKE_PORT = int(os.environ.get("ZMQ_WAKE_PORT", "5559"))
ZMQ_SPEAKING_PORT = int(os.environ.get("ZMQ_SPEAKING_PORT", "5563"))
VOICE_WINDOW_SEC = float(os.environ.get("VOICE_WINDOW_SEC", "5"))
VOICE_CONSOLE_PORT = int(os.environ.get("VOICE_CONSOLE_PORT", "5565"))

# ── Dependencies ──────────────────────────────────────────────────────────
try:
    import zmq
except ImportError:
    logger.error("pyzmq required"); sys.exit(1)

try:
    import httpx
    HTTP_AVAILABLE = True
except ImportError:
    HTTP_AVAILABLE = False
    logger.warning("httpx not available — using urllib fallback")

running = True


# ── Confidence-Based Routing with Confirmation ───────────────────────────
#
# Each route has a human-readable label and keyword groups.
# Matching produces a confidence score (0.0–1.0):
#   HIGH (≥0.6)  → execute immediately, no confirmation needed
#   LOW  (0.2–0.6) → ask "Did you mean: {label}?" and wait for yes/no
#   NONE (<0.2)  → "I didn't understand"
#
# Thresholds are tuned for driving safety: better to ask once than
# to execute the wrong command while the driver is in traffic.

CONFIRM_THRESHOLD = 0.6   # above this → auto-execute
MINIMUM_THRESHOLD = 0.2   # below this → "didn't understand"
CONFIRMATION_TIMEOUT_SEC = 8  # driver has 8s to say yes/no

# Words that count as "yes" or "no" in confirmation context
YES_WORDS = {"yes", "yeah", "yep", "correct", "do it", "go ahead", "confirm", "sure", "ok", "okay", "affirmative"}
NO_WORDS = {"no", "nope", "cancel", "never mind", "nevermind", "stop", "don't", "negative"}

# ── Route Definitions ────────────────────────────────────────────────────
# Each route: (label, keyword_groups, action_dict)
# keyword_groups is a list of sets — each set is a "concept". The score
# is the fraction of concepts matched. More concept matches = higher score.

ROUTES: List[Tuple[str, List[set], Dict[str, Any]]] = [
    # ── Status & Health ────────────────────────────────────────────────
    ("system status", [
        {"status", "health", "system"},
        {"how are you", "how's it going", "are you okay"},
    ], {
        "endpoint": "/status",
        "method": "GET",
        "params": {},
        "response_template": "_format_status",
    }),

    ("processor temperature", [
        {"temperature", "thermal", "temp"},
        {"hot", "heat", "overheating", "warm"},
    ], {
        "endpoint": "/health/thermal",
        "method": "GET",
        "params": {},
        "response_template": "_format_thermal",
    }),

    # ── Vehicle / OBD ──────────────────────────────────────────────────
    ("engine telemetry", [
        {"engine", "motor"},
        {"rpm", "speed", "telemetry", "vehicle", "car"},
        {"coolant", "temperature"},
    ], {
        "endpoint": "/telemetry/cycle1",
        "method": "GET",
        "params": {},
        "response_template": "_format_telemetry",
    }),
    ("car status", [
        {"car status", "vehicle status", "how is the car", "car battery", "car data", "status of the car"},
    ], {
        "endpoint": "/telemetry/cycle1",
        "method": "GET",
        "params": {},
        "response_template": "_format_telemetry",
    }),

    # ── Devices ────────────────────────────────────────────────────────
    ("connected devices", [
        {"devices", "connected", "peripherals"},
        {"list", "show", "what"},
    ], {
        "endpoint": "/devices",
        "method": "GET",
        "params": {},
        "response_template": "_format_devices",
    }),

    # ── Features ───────────────────────────────────────────────────────
    ("feature list", [
        {"features", "capabilities", "what can you do", "help"},
        {"what can you do", "help", "list"},
    ], {
        "endpoint": "/features",
        "method": "GET",
        "params": {},
        "response_template": "_format_features",
    }),

    # ── LED Control ────────────────────────────────────────────────────
    ("turn lights off", [
        {"light", "lights", "led", "leds"},
        {"off", "turn off", "disable", "dark"},
    ], {
        "endpoint": "/led/state",
        "method": "PUT",
        "params": {"mode": "off"},
        "response_template": "_format_led_off",
    }),

    ("turn lights on", [
        {"light", "lights", "led", "leds"},
        {"on", "turn on", "enable", "bright"},
    ], {
        "endpoint": "/led/state",
        "method": "PUT",
        "params": {"mode": "on", "brightness": 128},
        "response_template": "_format_led_on",
    }),

    # ── Audio routing (ADR-0030) ───────────────────────────────────────
    # The phone routes come before the car ones: on a tie the first route wins.
    ("which speaker is in use", [
        {"which", "what", "where"},
        {"speaker", "output", "microphone", "audio"},
    ], {
        "endpoint": "/audio/settings",
        "method": "GET",
        "params": {},
        "response_template": "_format_audio_route",
    }),

    ("pair a bluetooth speaker", [
        {"pair", "pairing"},
        {"speaker", "headset", "headphones", "bluetooth"},
    ], {
        "endpoint": "/audio/bluetooth/pair",
        "method": "POST",
        "params": {},
        "response_template": "_format_bt_pair",
        "timeout": 10.0,
    }),

    ("use the phone speaker", [
        {"phone"},
        {"speaker", "speak", "talk"},
        {"use", "switch", "through"},
    ], {
        "endpoint": "/audio/settings",
        "method": "PUT",
        "params": {"reply_output": "phone_speaker"},
        "response_template": "_format_reply_output",
    }),

    ("use the car speaker", [
        {"car", "bluetooth speaker", "local", "own speaker"},
        {"speaker", "speakers"},
        {"use", "switch", "back"},
    ], {
        "endpoint": "/audio/settings",
        "method": "PUT",
        "params": {"reply_output": "pi_speaker"},
        "response_template": "_format_reply_output",
    }),

    ("use the bluetooth microphone", [
        {"bluetooth", "headset"},
        {"microphone", "mic"},
        {"use", "switch", "listen"},
    ], {
        "endpoint": "/audio/settings",
        "method": "PUT",
        "params": {"mic_transport": "bluetooth"},
        "response_template": "_format_mic",
    }),

    ("use the phone microphone", [
        {"phone"},
        {"microphone", "mic"},
        {"use", "switch", "listen"},
    ], {
        "endpoint": "/audio/settings",
        "method": "PUT",
        "params": {"mic_transport": "wifi"},
        "response_template": "_format_mic",
    }),
]


def _score_route(text: str, keyword_groups: List[set]) -> float:
    """Score how well a transcript matches a route's keyword groups.

    Each keyword group represents a concept. The score is the fraction
    of concept groups that have at least one keyword present in the text.
    This means matching 2/3 concept groups gives 0.67 (above CONFIRM_THRESHOLD),
    while matching 1/3 gives 0.33 (triggers confirmation).
    """
    if not keyword_groups:
        return 0.0
    matched = 0
    for group in keyword_groups:
        if any(kw in text for kw in group):
            matched += 1
    return matched / len(keyword_groups)


def route_command(transcript: str) -> Optional[Tuple[str, Dict[str, Any], float]]:
    """
    Match a transcript against all routes and return the best match.

    Returns (label, action_dict, confidence) or None if nothing matches.
    """
    text = transcript.lower().strip()

    best_label = None
    best_action = None
    best_score = 0.0

    for label, keyword_groups, action in ROUTES:
        score = _score_route(text, keyword_groups)
        if score > best_score:
            best_score = score
            best_label = label
            best_action = action

    if best_score < MINIMUM_THRESHOLD:
        return None

    return (best_label, best_action, best_score)


# ── Response Formatters ───────────────────────────────────────────────────
# These turn JSON API responses into natural speech.

def _format_status(data: dict) -> str:
    status = data.get("status", "unknown")
    cpu = data.get("cpu", {}).get("percent", "?")
    mem = data.get("memory", {}).get("percent", "?")
    devices = data.get("devices_connected", 0)
    return f"System is {status}. CPU at {cpu} percent, memory at {mem} percent, {devices} devices connected."


def _format_thermal(data: dict) -> str:
    temp = data.get("temperature_c")
    status = data.get("status", "unknown")
    if temp is None:
        return "Temperature sensor is not available."
    return f"Processor temperature is {temp:.0f} degrees celsius. Status: {status}."


def _format_telemetry(data: dict) -> str:
    """The canonical car envelope (``/telemetry/cycle1``, ADR-0009) in one sentence."""
    if not data.get("available"):
        return "I have no car data. Plug the diagnostic adapter in and switch the ignition on."
    envelope = data.get("telemetry") or {}
    signals = envelope.get("signals") or {}

    def value(name):
        v = (signals.get(name) or {}).get("value")
        return None if isinstance(v, bool) or not isinstance(v, (int, float)) else v

    said = []
    battery, rpm, coolant = value("battery_voltage"), value("engine_rpm"), value("coolant_temp_c")
    if battery is not None:
        said.append(f"battery {battery:.1f} volts")
    if rpm is not None:
        said.append("engine off" if rpm == 0 else f"engine at {int(rpm)} RPM")
    if coolant is not None:
        said.append(f"coolant {int(coolant)} degrees")
    if not said:
        return "The car sends data, but no battery, engine or coolant reading yet."
    text = ", ".join(said)
    text = text[0].upper() + text[1:] + "."
    if str(envelope.get("source", "")).lower().startswith("sim"):
        text += " This is simulated data."
    return text


def _format_devices(data: dict) -> str:
    count = data.get("count", 0)
    if count == 0:
        return "No devices connected."
    devices = data.get("devices", [])
    names = [d.get("name", d.get("device_id", "unknown")) for d in devices[:5]]
    return f"{count} devices connected: {', '.join(names)}."


def _format_features(data: dict) -> str:
    total = data.get("total", 0)
    summary = data.get("summary", {})
    parts = [f"{v} {k.lower().replace('_', ' ')}" for k, v in summary.items()]
    return f"MIA has {total} features: {', '.join(parts)}."


def _format_led_off(data: dict) -> str:
    return "Lights turned off."


def _format_led_on(data: dict) -> str:
    brightness = data.get("brightness", "default")
    return f"Lights turned on at brightness {brightness}."


def _spoken_output(data: dict) -> str:
    return ((data.get("route") or {}).get("output") or {}).get("spoken") or "Pi speaker"


def _spoken_mic(data: dict) -> str:
    effective = (data.get("effective") or {}).get("mic_transport")
    local = (data.get("route") or {}).get("input")
    if effective == "bluetooth":
        return "the Bluetooth microphone"
    if local:
        return "the phone microphone when it streams, otherwise the USB microphone"
    return "the phone microphone"


def _format_audio_route(data: dict) -> str:
    return f"I'm speaking through the {_spoken_output(data)}, and listening to {_spoken_mic(data)}."


def _format_bt_pair(data: dict) -> str:
    state = (data.get("pairing") or {}).get("state")
    if state in ("searching", "pairing"):
        return "Looking for a speaker or headset in pairing mode. I'll say when it's connected."
    return "A pairing is already running. I'll say when it's done."


def _format_reply_output(data: dict) -> str:
    chosen = data.get("reply_output")
    effective = (data.get("effective") or {}).get("reply_output")
    if chosen == "phone_speaker" and effective != "phone_speaker":
        return (
            "Okay. The phone speaks my replies while the MIA app's voice screen is open. "
            f"Until then I use the {_spoken_output(data)}."
        )
    return f"Okay, using the {_spoken_output(data)}."


def _format_mic(data: dict) -> str:
    chosen = data.get("mic_transport")
    effective = (data.get("effective") or {}).get("mic_transport")
    if chosen == "bluetooth" and effective != "bluetooth":
        return "Okay. No Bluetooth microphone is connected yet. I'll switch to it when one connects."
    return f"Okay, listening to {_spoken_mic(data)}."


# ── Formatter Lookup ─────────────────────────────────────────────────────
FORMATTERS = {
    "_format_status": _format_status,
    "_format_thermal": _format_thermal,
    "_format_telemetry": _format_telemetry,
    "_format_devices": _format_devices,
    "_format_features": _format_features,
    "_format_led_off": _format_led_off,
    "_format_led_on": _format_led_on,
    "_format_audio_route": _format_audio_route,
    "_format_bt_pair": _format_bt_pair,
    "_format_reply_output": _format_reply_output,
    "_format_mic": _format_mic,
}


# ── API Client ────────────────────────────────────────────────────────────

def api_headers() -> Dict[str, str]:
    """The Pi's own API key from ``/etc/mia/environment``: with auth on, every route but /health needs it."""
    key = os.environ.get("MIA_API_KEY", "").strip()
    return {"X-API-Key": key} if key else {}


def call_api(endpoint: str, method: str = "GET", params: dict = None, timeout: float = 5.0) -> Optional[dict]:
    """Call the FastAPI endpoint and return the JSON response."""
    url = f"{API_BASE_URL}{endpoint}"
    headers = api_headers()
    try:
        if HTTP_AVAILABLE:
            with httpx.Client(timeout=timeout, headers=headers) as client:
                if method == "GET":
                    r = client.get(url)
                elif method == "PUT":
                    r = client.put(url, json=params or {})
                elif method == "POST":
                    r = client.post(url, json=params or {})
                else:
                    return None
                r.raise_for_status()
                return r.json()
        else:
            import urllib.request
            import urllib.error
            req = urllib.request.Request(url, headers=headers)
            if method in ("PUT", "POST") and params:
                req.data = json.dumps(params).encode()
                req.add_header("Content-Type", "application/json")
                req.method = method
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read())
    except Exception as e:
        logger.error(f"API call failed: {method} {url} — {e}")
        return None


# ── Main Loop ─────────────────────────────────────────────────────────────

def _execute_action(action: Dict[str, Any]) -> str:
    """Execute a matched action and return the spoken response."""
    api_result = call_api(
        action["endpoint"],
        action["method"],
        action.get("params"),
        timeout=float(action.get("timeout", 5.0)),
    )
    if api_result is None:
        return "Sorry, I couldn't reach the system right now."

    template_name = action.get("response_template")
    formatter = FORMATTERS.get(template_name) if template_name else None
    if formatter:
        return formatter(api_result)
    return str(api_result)


def _publish_response(
    pub,
    text: str,
    transcript: str,
    route_endpoint: Optional[str],
    utterance_id: Optional[int] = None,
    language: Optional[str] = None,
    length_scale: Optional[float] = None,
):
    """Publish a spoken response to the TTS service."""
    event = {
        "text": text,
        "source_transcript": transcript,
        "route": route_endpoint,
        "timestamp": datetime.now().isoformat(),
    }
    if utterance_id is not None:
        # TTS echoes it in its speaking events so the state machine can match them to what it said.
        event["utterance_id"] = utterance_id
    if language is not None:
        event["language"] = language
    if length_scale is not None:
        event["length_scale"] = length_scale
    pub.send_multipart([
        b"mia/voice/response",
        json.dumps(event).encode()
    ])
    logger.info(f"Response: '{text[:80]}'")


def _start_alerts(notices) -> None:
    """Start the thread that watches the Pi, its audio and the car link and queues what MIA should say."""
    try:
        from services import voice_alerts
        from services.audio_route import AudioRouter, console_alive
    except ImportError as exc:
        logger.error(f"Voice alerts unavailable: {exc}")
        return
    audio = AudioRouter()

    def emit(command) -> None:
        try:
            notices.put_nowait(command)
        except queue.Full:
            logger.warning("voice alert dropped, queue full: %s", getattr(command, "phrase", command))

    thread = threading.Thread(
        target=voice_alerts.run,
        kwargs={
            "emit": emit,
            "collect": lambda: voice_alerts.collect_facts(
                audio, lambda: call_api("/telemetry/cycle1", "GET", {}, timeout=3.0), console_alive
            ),
            "running": lambda: running,
        },
        name="voice-alerts",
        daemon=True,
    )
    thread.start()
    logger.info("Voice alerts and hints on")


def main_fsm():
    """Run the router as a thin shell around the voice state machine (ADR-0011).

    Wake events, transcripts and TTS speaking events go in; speech and LED or tone cues come out.
    The machine decides everything in between, including the five second window.
    """
    global running

    from services.voice_fsm.bridge import RouterBridge, parts_from_route
    from services.voice_fsm.events import (
        SPEAKING_TOPIC,
        decode_speaking_event,
        encode_listen,
        feedback_frames,
    )
    from services.voice_fsm.machine import VoiceMachine
    from services.voice_fsm.personas import Phrasebook
    from services.voice_fsm.settings_store import SettingsStore
    from services.voice_fsm.wire import EnvelopeRouter, Service
    from services.voice_fsm.wire.bridge_service import BridgeVoiceService
    from services.voice_fsm.wire.zmq_hub import ZmqHub

    def handle_signal(signum, frame):
        global running
        running = False

    signal.signal(signal.SIGTERM, handle_signal)
    signal.signal(signal.SIGINT, handle_signal)

    logger.info("MIA Voice Command Router starting (voice state machine)")
    ctx = zmq.Context()

    def subscribe(port: int, topic: bytes):
        sock = ctx.socket(zmq.SUB)
        sock.connect(f"tcp://localhost:{port}")
        sock.subscribe(topic)
        return sock

    transcripts = subscribe(ZMQ_TRANSCRIPT_PORT, b"mia/voice/transcript")
    wakes = subscribe(ZMQ_WAKE_PORT, b"mia/voice/wake")
    speaking = subscribe(ZMQ_SPEAKING_PORT, SPEAKING_TOPIC)

    pub = ctx.socket(zmq.PUB)
    pub.bind(f"tcp://*:{ZMQ_PUB_PORT}")

    # The settings the driver chose last time (ADR-0019); the console process reads the same file.
    store = SettingsStore.from_env()
    stored = store.load()
    book = Phrasebook.load()
    machine = VoiceMachine(
        time.monotonic,
        window_sec=VOICE_WINDOW_SEC,
        verbosity=stored.verbosity,
        persona=stored.persona,
        personas=book.names,
        language=stored.language,
        languages=book.languages,
    )

    def speak(text: str, utterance_id: int) -> None:
        # TTS picks the voice for the language and the speed for the persona (ADR-0015).
        _publish_response(
            pub, text, "", None, utterance_id,
            language=machine.language, length_scale=book.length_scale(machine.persona),
        )

    bridge = RouterBridge(
        machine,
        classify=lambda text: parts_from_route(route_command(text), CONFIRM_THRESHOLD),
        execute=lambda part: _execute_action(part.args["action"]),
        publish_text=speak,
        publish_feedback=lambda fb: pub.send_multipart(list(feedback_frames(fb))),
        on_settings=store.save,
        phrasebook=book,
        # No wake word: a console or wheel Wake starts the recogniser through this topic (ADR-0020).
        on_listen=lambda: pub.send_multipart(list(encode_listen())),
    )

    # The console's side door: the API relays /ws/voice to this machine over loopback (ADR-0020). The router
    # keeps running without it if the port cannot be bound.
    hub = None
    try:
        envelope_router = EnvelopeRouter()
        envelope_router.register(Service.VOICE, BridgeVoiceService(bridge))
        hub = ZmqHub(envelope_router, ctx, VOICE_CONSOLE_PORT)
        logger.info(f"Voice console hub on 127.0.0.1:{hub.port}")
    except Exception as exc:
        logger.error(f"Voice console hub unavailable: {exc}")
        hub = None

    poller = zmq.Poller()
    for sock in (transcripts, wakes, speaking):
        poller.register(sock, zmq.POLLIN)
    if hub is not None:
        poller.register(hub.socket, zmq.POLLIN)

    # Alerts and hints (ADR-0031): read in a thread, said by the machine in this loop.
    notices: "queue.Queue" = queue.Queue(maxsize=32)
    if os.environ.get("VOICE_ALERTS", "1") != "0":
        _start_alerts(notices)

    try:
        while running:
            ready = dict(poller.poll(100))
            while not notices.empty():
                bridge.submit(notices.get_nowait())
            if wakes in ready:
                wakes.recv_multipart()
                bridge.on_wake()
            if speaking in ready:
                _, payload = speaking.recv_multipart()
                decoded = decode_speaking_event(payload)
                if decoded:
                    bridge.on_speaking(*decoded)
            if transcripts in ready:
                _, msg_data = transcripts.recv_multipart()
                bridge.on_transcript(json.loads(msg_data).get("text", ""))
            if hub is not None and hub.socket in ready:
                hub.service()
            bridge.poll()
            if hub is not None:
                hub.reap()
                hub.flush()  # what speech, TTS and the clock produced reaches every console
    finally:
        if hub is not None:
            hub.close()
        for sock in (transcripts, wakes, speaking, pub):
            sock.close()
        ctx.term()
        logger.info("Voice command router stopped")


def main():
    global running

    if os.environ.get("VOICE_FSM", "0") == "1":
        return main_fsm()

    def handle_signal(signum, frame):
        global running
        running = False

    signal.signal(signal.SIGTERM, handle_signal)
    signal.signal(signal.SIGINT, handle_signal)

    logger.info("MIA Voice Command Router starting")
    logger.info(f"  API: {API_BASE_URL}")
    logger.info(f"  Confirm threshold: {CONFIRM_THRESHOLD}, min: {MINIMUM_THRESHOLD}")

    ctx = zmq.Context()

    sub = ctx.socket(zmq.SUB)
    sub.connect(f"tcp://localhost:{ZMQ_TRANSCRIPT_PORT}")
    sub.subscribe(b"mia/voice/transcript")
    logger.info(f"Subscribed to mia/voice/transcript on port {ZMQ_TRANSCRIPT_PORT}")

    pub = ctx.socket(zmq.PUB)
    pub.bind(f"tcp://*:{ZMQ_PUB_PORT}")
    logger.info(f"Publishing responses on port {ZMQ_PUB_PORT}")

    poller = zmq.Poller()
    poller.register(sub, zmq.POLLIN)

    # Confirmation state: None when idle, dict when awaiting yes/no
    pending_confirmation: Optional[Dict[str, Any]] = None

    try:
        while running:
            events = dict(poller.poll(200))

            # ── Check confirmation timeout ────────────────────────────
            if pending_confirmation:
                elapsed = time.time() - pending_confirmation["timestamp"]
                if elapsed > CONFIRMATION_TIMEOUT_SEC:
                    logger.info("Confirmation timed out")
                    _publish_response(pub, "No confirmation received, cancelling.", "", None)
                    pending_confirmation = None

            if sub not in events:
                continue

            topic, msg_data = sub.recv_multipart()
            msg = json.loads(msg_data)
            transcript = msg.get("text", "")

            if not transcript:
                continue

            text_lower = transcript.lower().strip()
            logger.info(f"Received: '{transcript}'")

            # ── State: AWAITING_CONFIRMATION ──────────────────────────
            route_this = True  # should we route this transcript?

            if pending_confirmation:
                label = pending_confirmation["label"]
                action = pending_confirmation["action"]
                pending_confirmation = None

                if any(w in text_lower for w in YES_WORDS):
                    logger.info(f"Confirmed: {label}")
                    response_text = _execute_action(action)
                    _publish_response(pub, response_text, transcript, action["endpoint"])
                    route_this = False
                elif any(w in text_lower for w in NO_WORDS):
                    logger.info(f"Denied: {label}")
                    _publish_response(pub, "Okay, cancelled.", transcript, None)
                    route_this = False
                else:
                    # Not a clear yes/no — cancel and route as new command
                    logger.info("Unclear confirmation, routing as new command")

            if not route_this:
                continue

            # ── State: IDLE — route new command ───────────────────────
            logger.info(f"Routing: '{transcript}'")
            match = route_command(transcript)

            if match is None:
                _publish_response(
                    pub,
                    f"Sorry, I didn't understand: {transcript}",
                    transcript,
                    None,
                )
                continue

            label, action, confidence = match
            logger.info(f"Matched '{label}' (confidence: {confidence:.2f})")

            if confidence >= CONFIRM_THRESHOLD:
                # High confidence → execute immediately
                response_text = _execute_action(action)
                _publish_response(pub, response_text, transcript, action["endpoint"])
            else:
                # Low confidence → ask for confirmation
                pending_confirmation = {
                    "label": label,
                    "action": action,
                    "timestamp": time.time(),
                }
                _publish_response(
                    pub,
                    f"Did you mean: {label}? Say yes or no.",
                    transcript,
                    None,
                )
                logger.info(f"Awaiting confirmation for '{label}'")

    finally:
        sub.close()
        pub.close()
        ctx.term()
        logger.info("Voice command router stopped")


if __name__ == "__main__":
    main()
