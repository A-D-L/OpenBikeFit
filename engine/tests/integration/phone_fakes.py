"""Test doubles for the phone link: a Nostr relay and a camera.

The relay speaks the part of NIP-01 the pairing uses (REQ, EVENT, OK, EOSE) and forwards
events to every matching subscription, like the public relays. The camera plays the part of
apps/phone-camera: it subscribes, sends an encrypted non-trickle offer and streams synthetic
video over WebRTC.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import fractions
import json
import socket
import threading
import time
import urllib.parse
from collections.abc import Generator
from concurrent.futures import Future
from dataclasses import dataclass, field

import numpy as np
import uvicorn
from aiortc import RTCConfiguration, RTCPeerConnection, RTCSessionDescription, VideoStreamTrack
from av import VideoFrame
from openbikefit.adapters.phone_link.crypto import SignalMessage, open_sealed, seal
from openbikefit.adapters.phone_link.relay import NostrChannel
from starlette.applications import Starlette
from starlette.routing import WebSocketRoute
from starlette.websockets import WebSocket, WebSocketDisconnect


@dataclass
class _Client:
    ws: WebSocket
    subscriptions: dict[str, dict[str, object]] = field(default_factory=lambda: {})


def _matches(flt: dict[str, object], ev: dict[str, object]) -> bool:
    kinds = flt.get("kinds")
    if isinstance(kinds, list) and ev.get("kind") not in kinds:
        return False
    for key, wanted in flt.items():
        if key.startswith("#") and isinstance(wanted, list):
            tags = ev.get("tags")
            values = [t[1] for t in tags if t[0] == key[1:]] if isinstance(tags, list) else []
            if not set(values) & set(wanted):
                return False
    return True


def nostr_relay_app() -> Starlette:
    clients: list[_Client] = []

    async def serve(ws: WebSocket) -> None:
        await ws.accept()
        me = _Client(ws)
        clients.append(me)
        try:
            while True:
                message = json.loads(await ws.receive_text())
                if message[0] == "REQ":
                    me.subscriptions[message[1]] = message[2]
                    await ws.send_text(json.dumps(["EOSE", message[1]]))
                elif message[0] == "EVENT":
                    ev = message[1]
                    await ws.send_text(json.dumps(["OK", ev["id"], True, ""]))
                    for client in list(clients):
                        for sub, flt in client.subscriptions.items():
                            if _matches(flt, ev):
                                with contextlib.suppress(Exception):
                                    await client.ws.send_text(json.dumps(["EVENT", sub, ev]))
        except WebSocketDisconnect:
            clients.remove(me)

    return Starlette(routes=[WebSocketRoute("/", serve)])


@contextlib.contextmanager
def running_relay() -> Generator[str]:
    """Serve a fake Nostr relay on a free loopback port; yields its ws:// URL."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(nostr_relay_app(), log_level="warning"))
    thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
    thread.start()
    deadline = time.monotonic() + 10
    while not server.started:
        if time.monotonic() > deadline:
            raise TimeoutError("fake relay did not start")
        time.sleep(0.02)
    try:
        yield f"ws://127.0.0.1:{port}"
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
        params = dict(urllib.parse.parse_qsl(fragment))
        self.room = params["room"]
        self.key = base64.urlsafe_b64decode(params["key"] + "=" * (-len(params["key"]) % 4))
        self.relays = tuple(params["relays"].split(","))
        self.connected = threading.Event()
        self.up: tuple[float, float] | None = (9.81, 0.0)  # held sideways, rotation lock on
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
        # Let cancelled tasks (signalling sockets, keepalive) finish before the loop stops.
        pending = [t for t in asyncio.all_tasks() if t is not asyncio.current_task()]
        for task in pending:
            task.cancel()
        await asyncio.gather(*pending, return_exceptions=True)

    async def _run(self) -> None:
        pc = RTCPeerConnection(RTCConfiguration(iceServers=[]))
        self._pc = pc
        pc.addTrack(SyntheticTrack())
        sensors = pc.createDataChannel("sensors", ordered=False, maxRetransmits=0)

        @sensors.on("open")  # pyright: ignore[reportUnknownMemberType, reportUntypedFunctionDecorator]
        def on_open() -> None:  # pyright: ignore[reportUnusedFunction]
            if self.up is not None:
                sensors.send(json.dumps({"up": list(self.up)}))

        @pc.on("connectionstatechange")
        def on_state() -> None:  # pyright: ignore[reportUnusedFunction]
            if pc.connectionState == "connected":
                self.connected.set()

        async with NostrChannel(self.relays, self.room) as channel:
            await pc.setLocalDescription(await pc.createOffer())
            offer = SignalMessage("offer", pc.localDescription.sdp)
            await channel.send(seal(self.key, self.room, offer))
            async for incoming in channel.messages():
                answer = open_sealed(self.key, self.room, incoming.content)
                await pc.setRemoteDescription(RTCSessionDescription(answer.sdp, "answer"))
                return
