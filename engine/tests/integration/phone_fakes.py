"""Test doubles for the phone link: the relay (same protocol as services/relay) and a camera.

The camera plays the part of apps/phone-camera: it joins the room, sends an encrypted
non-trickle offer once the engine is there, and streams synthetic video over WebRTC.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import fractions
import json
import secrets
import socket
import threading
import time
from collections.abc import Generator
from concurrent.futures import Future
from dataclasses import dataclass, field

import numpy as np
import uvicorn
from aiortc import RTCConfiguration, RTCPeerConnection, RTCSessionDescription, VideoStreamTrack
from av import VideoFrame
from openbikefit.adapters.phone_link.crypto import SignalMessage, b64url, open_sealed, seal
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route, WebSocketRoute
from starlette.websockets import WebSocket, WebSocketDisconnect
from websockets.asyncio.client import connect

ROOM_TTL_S = 300


@dataclass
class _Room:
    peers: dict[str, WebSocket] = field(default_factory=lambda: {})


def relay_app() -> Starlette:
    rooms: dict[str, _Room] = {}

    async def create(_: Request) -> JSONResponse:
        room = b64url(secrets.token_bytes(16))
        rooms[room] = _Room()
        return JSONResponse({"room": room, "expires_in_s": ROOM_TTL_S}, status_code=201)

    async def join(ws: WebSocket) -> None:
        room = rooms.get(ws.path_params["room"])
        role = ws.query_params.get("role")
        if room is None or role not in ("host", "camera") or role in room.peers:
            await ws.close(1008)
            return
        other = "camera" if role == "host" else "host"
        await ws.accept()
        room.peers[role] = ws
        if other in room.peers:
            await room.peers[other].send_text(json.dumps({"type": "peer.joined", "role": role}))
            await ws.send_text(json.dumps({"type": "peer.joined", "role": other}))
        try:
            while True:
                data = await ws.receive_text()
                if other in room.peers:
                    await room.peers[other].send_text(json.dumps({"type": "relay", "data": data}))
        except WebSocketDisconnect:
            room.peers.pop(role, None)
            if other in room.peers:
                with contextlib.suppress(Exception):
                    await room.peers[other].send_text(
                        json.dumps({"type": "peer.left", "role": role})
                    )

    return Starlette(
        routes=[
            Route("/v1/rooms", create, methods=["POST"]),
            WebSocketRoute("/v1/rooms/{room}/ws", join),
        ]
    )


@contextlib.contextmanager
def running_relay() -> Generator[str]:
    """Serve the fake relay on a free loopback port; yields its http:// base URL."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(relay_app(), log_level="warning"))
    thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
    thread.start()
    deadline = time.monotonic() + 10
    while not server.started:
        if time.monotonic() > deadline:
            raise TimeoutError("fake relay did not start")
        time.sleep(0.02)
    try:
        yield f"http://127.0.0.1:{port}"
    finally:
        server.should_exit = True
        thread.join(5)


class SyntheticTrack(VideoStreamTrack):
    """A moving gradient, 640×480."""

    def __init__(self) -> None:
        super().__init__()
        self._i = 0

    async def recv(self) -> VideoFrame:  # pyright: ignore[reportIncompatibleMethodOverride]
        pts, time_base = await self.next_timestamp()
        self._i += 1
        image = np.zeros((480, 640, 3), np.uint8)
        image[:, :, 1] = np.uint8(self._i % 256)
        image[:, (self._i * 4) % 640, :] = 255
        frame = VideoFrame.from_ndarray(image, format="bgr24")
        frame.pts = pts
        frame.time_base = fractions.Fraction(time_base)
        return frame


class FakeCamera:
    """The phone page, in a thread with its own event loop."""

    def __init__(self, link: str) -> None:
        _page, fragment = link.split("#", 1)
        params = dict(p.split("=", 1) for p in fragment.split("&"))
        self.room = params["room"]
        self.key = bytes.fromhex(_b64url_to_hex(params["key"]))
        relay = params["relay"].replace("%3A", ":").replace("%2F", "/")
        self.socket_url = f"{relay}/v1/rooms/{self.room}/ws?role=camera"
        self.connected = threading.Event()
        self._loop = asyncio.new_event_loop()
        self._pc: RTCPeerConnection | None = None
        self._task: Future[None]
        self._thread = threading.Thread(target=self._loop.run_forever, daemon=True)

    def start(self) -> None:
        self._thread.start()
        self._task = asyncio.run_coroutine_threadsafe(self._run(), self._loop)

    def stop(self) -> None:
        asyncio.run_coroutine_threadsafe(self._shutdown(), self._loop).result(10)
        self._loop.call_soon_threadsafe(self._loop.stop)
        self._thread.join(5)
        self._loop.close()

    async def _shutdown(self) -> None:
        self._task.cancel()
        if self._pc is not None:
            await self._pc.close()
        # Let cancelled tasks (signalling socket, keepalive) finish before the loop stops.
        pending = [t for t in asyncio.all_tasks() if t is not asyncio.current_task()]
        for task in pending:
            task.cancel()
        await asyncio.gather(*pending, return_exceptions=True)

    async def _run(self) -> None:
        pc = RTCPeerConnection(RTCConfiguration(iceServers=[]))
        self._pc = pc
        pc.addTrack(SyntheticTrack())

        @pc.on("connectionstatechange")
        def on_state() -> None:  # pyright: ignore[reportUnusedFunction]
            if pc.connectionState == "connected":
                self.connected.set()

        async with connect(self.socket_url) as ws:
            async for raw in ws:
                message = json.loads(raw)
                if message["type"] == "peer.joined":
                    await pc.setLocalDescription(await pc.createOffer())
                    offer = SignalMessage("offer", pc.localDescription.sdp)
                    await ws.send(seal(self.key, self.room, offer))
                elif message["type"] == "relay":
                    answer = open_sealed(self.key, self.room, message["data"])
                    await pc.setRemoteDescription(RTCSessionDescription(answer.sdp, "answer"))
                    return


def _b64url_to_hex(text: str) -> str:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4)).hex()
