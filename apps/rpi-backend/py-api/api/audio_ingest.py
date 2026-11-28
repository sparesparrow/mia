"""The phone's microphone as the car's audio input: ``/ws/audio`` (ADR-0021, REQ-VOICE-027).

Off unless ``VOICE_PHONE_MIC=1``. Needs the ``X-API-Key`` header with the ``write`` scope when keys are configured.

Protocol:

1. The first frame is text: ``{"v":1,"fmt":"s16le","rate":16000,"ch":1,"frame_ms":30}``. The answer is
   ``{"ok":true}``; anything else (a different format, a binary frame, no frame in ``HELLO_SEC``) closes with 1003.
2. Then binary frames, each a whole multiple of 960 bytes (30 ms of 16 kHz s16le mono). Others are dropped and counted.
   Further text frames are ignored.
3. The server sends text ``{"mic":"muted","reason":"speaking"}`` while MIA speaks and ``{"mic":"open"}`` after,
   for the phone's indicator only. The gate that matters is in ``audio_capture``.

One audio WebSocket at a time: a new one replaces the old, which closes with 1008. Frames go to a ZeroMQ PUSH socket
(high-water mark 8, no blocking); when the Pi side does not keep up they are dropped and counted, never queued.
The handler ends as soon as the client is gone; the speaking watcher is cancelled with it. Only counts are logged.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
from typing import Any, Optional

from fastapi import WebSocket

logger = logging.getLogger(__name__)

FRAME_BYTES = 960
HELLO = {"v": 1, "fmt": "s16le", "rate": 16000, "ch": 1, "frame_ms": 30}
HELLO_SEC = 5.0
PUSH_HWM = 8
DEFAULT_INGEST_PORT = 5566
DEFAULT_SPEAKING_PORT = 5563
CLOSE_POLICY = 1008
CLOSE_UNSUPPORTED = 1003


def enabled() -> bool:
    return os.environ.get("VOICE_PHONE_MIC", "0") == "1"


def ingest_endpoint() -> str:
    explicit = os.environ.get("VOICE_AUDIO_INGEST_ENDPOINT")
    if explicit:
        return explicit
    return f"tcp://127.0.0.1:{int(os.environ.get('ZMQ_AUDIO_INGEST_PORT', DEFAULT_INGEST_PORT))}"


def speaking_endpoint() -> str:
    explicit = os.environ.get("VOICE_SPEAKING_ENDPOINT")
    if explicit:
        return explicit
    return f"tcp://127.0.0.1:{int(os.environ.get('ZMQ_SPEAKING_PORT', DEFAULT_SPEAKING_PORT))}"


class ZmqSink:
    """PUSH socket to ``audio_capture``: never blocks, drops when the peer is not keeping up."""

    def __init__(self, endpoint: str) -> None:
        import zmq

        self._zmq = zmq
        self._context = zmq.Context()
        self._sock = self._context.socket(zmq.PUSH)
        self._sock.setsockopt(zmq.LINGER, 0)
        self._sock.setsockopt(zmq.SNDHWM, PUSH_HWM)
        self._sock.connect(endpoint)

    def send(self, frame: bytes) -> bool:
        try:
            self._sock.send(frame, self._zmq.NOBLOCK)
            return True
        except self._zmq.Again:
            return False

    def close(self) -> None:
        self._sock.close(0)
        self._context.term()


_sink: Optional[Any] = None
_active: Optional["_Session"] = None


def set_sink(sink: Optional[Any]) -> None:
    """Replace the frame sink (tests, or to close the socket); the next session builds a ZmqSink if None."""
    global _sink
    if _sink is not None and _sink is not sink and hasattr(_sink, "close"):
        _sink.close()
    _sink = sink


def _get_sink() -> Any:
    global _sink
    if _sink is None:
        _sink = ZmqSink(ingest_endpoint())
    return _sink


class _Session:
    def __init__(self) -> None:
        self.replaced = asyncio.Event()
        self.frames = 0
        self.dropped_bad = 0
        self.dropped_full = 0

    def count_line(self) -> str:
        return f"frames={self.frames} dropped_bad={self.dropped_bad} dropped_full={self.dropped_full}"


def _hello_ok(text: Optional[str]) -> bool:
    if text is None:
        return False
    try:
        return json.loads(text) == HELLO
    except ValueError:
        return False


def _push(session: _Session, data: bytes) -> None:
    if not data or len(data) % FRAME_BYTES:
        session.dropped_bad += 1
        return
    sink = _get_sink()
    for start in range(0, len(data), FRAME_BYTES):
        if sink.send(data[start : start + FRAME_BYTES]):
            session.frames += 1
        else:
            session.dropped_full += 1


async def speaking_events():
    """Yield ``started`` and ``finished`` as TTS publishes them (``mia/voice/speaking``)."""
    try:
        import zmq
        import zmq.asyncio as zmq_asyncio

        from services.voice_fsm.events import SPEAKING_TOPIC, decode_speaking
    except ImportError:
        return
    context = zmq_asyncio.Context()
    sub = context.socket(zmq.SUB)
    sub.setsockopt(zmq.LINGER, 0)
    sub.connect(speaking_endpoint())
    sub.subscribe(SPEAKING_TOPIC)
    try:
        while True:
            _, payload = await sub.recv_multipart()
            event = decode_speaking(payload)
            if event:
                yield event
    finally:
        sub.close(0)
        context.term()


async def _tell_speaking(websocket: WebSocket) -> None:
    """Forward the start and end of MIA's speech to the phone, for its indicator."""
    depth = 0
    muted = False
    try:
        async for event in speaking_events():
            depth = depth + 1 if event == "started" else max(0, depth - 1)
            if (depth > 0) != muted:
                muted = depth > 0
                message = {"mic": "muted", "reason": "speaking"} if muted else {"mic": "open"}
                await websocket.send_text(json.dumps(message))
    except Exception as exc:  # the socket is gone; the session ends on its own
        logger.debug("speaking watcher ended: %s", type(exc).__name__)


async def _handshake(websocket: WebSocket) -> bool:
    try:
        message = await asyncio.wait_for(websocket.receive(), HELLO_SEC)
    except asyncio.TimeoutError:
        message = {}
    if message.get("type") == "websocket.disconnect":
        return False
    if not _hello_ok(message.get("text")):
        await websocket.close(code=CLOSE_UNSUPPORTED)
        return False
    await websocket.send_text(json.dumps({"ok": True}))
    return True


async def serve(websocket: WebSocket) -> None:
    global _active
    from api.auth import authenticate_websocket

    # Authenticate first, so an unauthenticated probe cannot tell whether the microphone is on.
    if not await authenticate_websocket(websocket, scope="write"):  # closes with 1008 on failure
        return
    if not enabled():
        await websocket.close(code=CLOSE_POLICY)
        return
    await websocket.accept()
    if not await _handshake(websocket):
        return

    session = _Session()
    if _active is not None:
        _active.replaced.set()
    _active = session
    watcher = asyncio.create_task(_tell_speaking(websocket))
    replaced = asyncio.create_task(session.replaced.wait())
    try:
        while True:
            receive = asyncio.create_task(websocket.receive())
            await asyncio.wait({receive, replaced}, return_when=asyncio.FIRST_COMPLETED)
            if not receive.done():  # replaced by a newer session
                receive.cancel()
                await websocket.close(code=CLOSE_POLICY)
                break
            message = receive.result()
            if message["type"] == "websocket.disconnect":
                break
            data = message.get("bytes")
            if data is not None:
                _push(session, data)
    except Exception as exc:  # a client that vanishes mid-frame ends its session, nothing else
        logger.info("audio session ended: %s", type(exc).__name__)
    finally:
        watcher.cancel()
        replaced.cancel()
        if _active is session:
            _active = None
        logger.info("audio session closed: %s", session.count_line())
