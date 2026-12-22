"""Phone camera over WebRTC (aiortc), signalled through public relays (ARCHITECTURE.md §12).

The phone page makes a non-trickle offer (every LAN candidate inside), encrypted with the key of
the QR code; the engine answers the same way, through a few public Nostr relays at once. Then
video flows directly over the local network and the relays are no longer used. The first valid
offer wins: one phone per QR code. aiortc needs an event loop: it runs in a thread of its own, and
frames reach the pipeline through a small queue that drops the oldest frame when full.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import queue
import threading
import time
from collections.abc import Callable, Coroutine, Iterator
from concurrent.futures import Future
from dataclasses import dataclass, replace
from typing import Any

import numpy as np
from aiortc import (
    MediaStreamTrack,
    RTCConfiguration,
    RTCPeerConnection,
    RTCSessionDescription,
)
from aiortc.mediastreams import MediaStreamError
from av import VideoFrame
from websockets.exceptions import WebSocketException

from openbikefit.adapters.phone_link.crypto import (
    SignalError,
    SignalMessage,
    new_key,
    open_sealed,
    seal,
)
from openbikefit.adapters.phone_link.motion import (
    MOTION_GRACE_S,
    SENSOR_CHANNEL,
    MotionTracker,
    parse_sensor,
)
from openbikefit.adapters.phone_link.relay import NostrChannel, PairingConfig, RelayError, new_room
from openbikefit.adapters.phone_link.tuning import RateMeter, with_bitrate_floor
from openbikefit.application.ports import (
    Frame,
    FrameSource,
    PairingState,
    PairingStatus,
    PairingTicket,
    SourceInfo,
)
from openbikefit.domain.errors import PhoneNotConnectedError

log = logging.getLogger(__name__)

LOG_EVERY_FRAMES = 300  # about every 10 s at 30 frames/s
FRAME_QUEUE_SIZE = 2  # the runner drops late frames anyway: never build a backlog here
NOMINAL_FPS = 30.0  # informative only; kinematics uses the RTP time stamps
READ_POLL_S = 0.25
STOP_TIMEOUT_S = 5.0
SOURCE_ID = "phone"
# PairingStatus.error once a link is lost (see PairingOut.error in the API schema).
ERROR_PHONE_DISCONNECTED = "phone_disconnected"  # the phone hung up or stopped its video
ERROR_CONNECTION_FAILED = "connection_failed"  # the network path failed, or negotiation did
ERROR_RELAY_UNREACHABLE = "relay_unreachable"
_LINKED = (PairingState.CONNECTING, PairingState.CONNECTED)


@dataclass(frozen=True, slots=True)
class _Closed:
    """End-of-stream marker in the frame queue."""


_END = _Closed()


class _LoopThread:
    """An asyncio loop running in a daemon thread, started on first use."""

    def __init__(self) -> None:
        self._loop: asyncio.AbstractEventLoop | None = None
        self._lock = threading.Lock()

    def submit[T](self, coro: Coroutine[Any, Any, T]) -> Future[T]:
        return asyncio.run_coroutine_threadsafe(coro, self._get())

    def _get(self) -> asyncio.AbstractEventLoop:
        with self._lock:
            if self._loop is None:
                loop = asyncio.new_event_loop()
                threading.Thread(
                    target=loop.run_forever, name="obf-phone-link", daemon=True
                ).start()
                self._loop = loop
            return self._loop

    def close(self) -> None:
        with self._lock:
            loop, self._loop = self._loop, None
        if loop is None:
            return
        # Cancel what is left (signalling socket, decoders) so that nothing is destroyed pending.
        with contextlib.suppress(Exception):
            asyncio.run_coroutine_threadsafe(_cancel_all(), loop).result(STOP_TIMEOUT_S)
        loop.call_soon_threadsafe(loop.stop)


async def _cancel_all() -> None:
    tasks = [t for t in asyncio.all_tasks() if t is not asyncio.current_task()]
    for task in tasks:
        task.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)


class PhoneSource:
    """Frames of the connected phone, for the pipeline runner (a ``FrameSource``)."""

    def __init__(self, info: SourceInfo, frames: queue.Queue[Frame | _Closed]) -> None:
        self._info = info
        self._queue = frames
        self._closed = threading.Event()

    @property
    def info(self) -> SourceInfo:
        return self._info

    @property
    def closed(self) -> bool:
        return self._closed.is_set()

    def frames(self) -> Iterator[Frame]:
        while not self._closed.is_set():
            try:
                item = self._queue.get(timeout=READ_POLL_S)
            except queue.Empty:
                continue
            if isinstance(item, _Closed):
                return
            yield item

    def close(self) -> None:
        self._closed.set()


def put_latest(q: queue.Queue[Frame | _Closed], item: Frame | _Closed) -> None:
    """Put without blocking; when full, drop the oldest item first."""
    while True:
        try:
            q.put_nowait(item)
            return
        except queue.Full:
            with contextlib.suppress(queue.Empty):
                q.get_nowait()


class WebRtcPairing:
    """``PairingService`` over public relays and aiortc. One phone at a time."""

    def __init__(
        self,
        config: PairingConfig,
        wall: Callable[[], float] = time.time,
        clock: Callable[[], float] = time.monotonic,
        motion_grace_s: float = MOTION_GRACE_S,
    ) -> None:
        self._config = config
        self._wall = wall
        self._clock = clock
        self._loop = _LoopThread()
        self._lock = threading.Lock()
        self._status = PairingStatus(PairingState.IDLE)
        self._generation = 0  # increments on every start/stop: stale tasks stop updating
        self._task: Future[None] | None = None
        self._pc: RTCPeerConnection | None = None
        self._consumer: tuple[PhoneSource, queue.Queue[Frame | _Closed]] | None = None
        self._frame_id = 0
        self._motion = MotionTracker(motion_grace_s)  # the phone's vertical (issue #46)

    # PairingService ---------------------------------------------------------------------------

    def start(self) -> PairingStatus:
        """A phone already connected (or connecting) is kept: see ``PairingService.start``."""
        with self._lock:
            kept = self._status.state if self._status.state in _LINKED else None
        if kept is not None:
            log.info("phone pairing: a phone is already %s, kept", kept.value)
            return self.status()
        self.stop()
        room, key = new_room(), new_key()
        ticket = PairingTicket(
            url=self._config.camera_link(room, key),
            room=room,
            expires_at=self._wall() + self._config.ttl_s,
        )
        with self._lock:
            self._generation += 1
            generation = self._generation
            self._motion.restart(generation)
            self._status = PairingStatus(PairingState.WAITING, ticket)
            self._task = self._loop.submit(self._run(generation, room, key))
        log.info("phone pairing: room open")
        return self.status()

    def status(self) -> PairingStatus:
        with self._lock:
            status = self._status
            if status.state is not PairingState.CONNECTED:
                return status
            motion = self._motion.state(self._clock())
            return replace(status, motion=motion, roll_deg=self._motion.roll_deg)

    def source(self) -> FrameSource:
        with self._lock:
            status = self._status
            if status.state is not PairingState.CONNECTED:
                raise PhoneNotConnectedError("no phone is connected")
            if self._consumer is not None:
                self._consumer[0].close()
            frames: queue.Queue[Frame | _Closed] = queue.Queue(FRAME_QUEUE_SIZE)
            info = SourceInfo(
                width=status.width or 0,
                height=status.height or 0,
                fps=NOMINAL_FPS,
                frame_count=None,
                device=SOURCE_ID,
            )
            source = PhoneSource(info, frames)
            self._consumer = (source, frames)
            return source

    def stop(self) -> PairingStatus:
        with self._lock:
            self._generation += 1
            self._motion.restart(self._generation)
            task, self._task = self._task, None
            pc, self._pc = self._pc, None
            was = self._status.state
            if was is PairingState.WAITING or was in _LINKED:
                self._status = replace(self._status, state=PairingState.CLOSED, error=None)
                log.info("phone pairing: closed by the user (was %s)", was.value)
            self._end_consumer()
        if task is not None:
            task.cancel()
        if pc is not None:
            with contextlib.suppress(Exception):
                self._loop.submit(pc.close()).result(STOP_TIMEOUT_S)
        return self.status()

    def close(self) -> None:
        self.stop()
        self._loop.close()

    # inside the loop thread ---------------------------------------------------------------------

    def _set(self, generation: int, **changes: Any) -> None:
        with self._lock:
            if generation == self._generation:
                self._status = replace(self._status, **changes)

    def _current(self, generation: int) -> bool:
        with self._lock:
            return generation == self._generation

    async def _run(self, generation: int, room: str, key: bytes) -> None:
        try:
            async with asyncio.timeout(self._config.ttl_s):
                connected = await self._signal(generation, room, key)
        except TimeoutError:
            if self._current(generation):
                log.info("phone pairing: code expired")
            self._set(generation, state=PairingState.EXPIRED)
            return
        except (OSError, WebSocketException, RelayError) as e:
            log.warning("phone pairing: relay error: %s", e)
            self._set(generation, state=PairingState.FAILED, error=ERROR_RELAY_UNREACHABLE)
            return
        except Exception as e:
            # Negotiation went wrong (an unusual offer, an aiortc error): say so instead of
            # staying "connecting" forever, which would also keep start() from opening a room.
            log.warning("phone pairing: negotiation failed: %r", e, exc_info=True)
            await self._fail(generation)
            return
        if connected:
            await self._connected(generation)

    async def _signal(self, generation: int, room: str, key: bytes) -> bool:
        """Answer the first valid offer of the room; True once the media path is up."""
        async with NostrChannel(self._config.relays, room) as channel:
            async for incoming in channel.messages():
                try:
                    offer = open_sealed(key, room, incoming.content)
                except SignalError as e:
                    # Not sealed with this QR code's key: never negotiate with it, keep waiting
                    # for the phone (a public relay may forward anything to anyone).
                    log.warning("phone pairing: ignored signalling message: %s", e)
                    continue
                if offer.type != "offer":
                    continue
                self._set(generation, state=PairingState.CONNECTING)
                return await self._answer(generation, channel, room, key, offer)
        return False

    async def _answer(
        self,
        generation: int,
        channel: NostrChannel,
        room: str,
        key: bytes,
        offer: SignalMessage,
    ) -> bool:
        pc = RTCPeerConnection(RTCConfiguration(iceServers=[]))  # LAN only (§12)
        with self._lock:
            if generation != self._generation:
                await pc.close()
                return False
            self._pc = pc
        up: asyncio.Future[bool] = asyncio.get_running_loop().create_future()
        consumers: set[asyncio.Task[None]] = set()

        @pc.on("datachannel")
        def on_channel(dc: Any) -> None:  # pyright: ignore[reportUnusedFunction]
            if getattr(dc, "label", None) != SENSOR_CHANNEL:
                return
            # Logged so that a real test tells "no channel" from "no reading" (issue #46).
            log.info("phone sensors channel open")

            @dc.on("close")  # pyright: ignore[reportUnknownMemberType, reportUntypedFunctionDecorator]
            def on_close() -> None:  # pyright: ignore[reportUnusedFunction]
                if self._current(generation):
                    log.info("phone sensors channel closed")

            @dc.on("message")  # pyright: ignore[reportUnknownMemberType, reportUntypedFunctionDecorator]
            def on_message(message: str | bytes) -> None:  # pyright: ignore[reportUnusedFunction]
                self._on_sensor(generation, message)

        @pc.on("track")
        def on_track(track: MediaStreamTrack) -> None:  # pyright: ignore[reportUnusedFunction]
            if track.kind == "video":
                task = asyncio.ensure_future(self._consume(generation, track))
                consumers.add(task)  # keep a reference until it ends
                task.add_done_callback(consumers.discard)

        @pc.on("connectionstatechange")
        def on_state() -> None:  # pyright: ignore[reportUnusedFunction]
            state = pc.connectionState
            if state == "connected" and not up.done():
                up.set_result(True)
            elif state in ("failed", "closed"):
                if not up.done():
                    up.set_result(False)
                self._on_ended(generation, failed=state == "failed")

        await pc.setRemoteDescription(RTCSessionDescription(sdp=offer.sdp, type="offer"))
        await pc.setLocalDescription(await pc.createAnswer())  # gathers every candidate
        answer = SignalMessage(type="answer", sdp=with_bitrate_floor(pc.localDescription.sdp))
        await channel.send(seal(key, room, answer))
        return await up

    async def _fail(self, generation: int) -> None:
        with self._lock:
            if generation != self._generation:
                return
            self._status = replace(
                self._status, state=PairingState.FAILED, error=ERROR_CONNECTION_FAILED
            )
            pc, self._pc = self._pc, None
            self._end_consumer()
        if pc is not None:
            with contextlib.suppress(Exception):
                await pc.close()

    async def _connected(self, generation: int) -> None:
        with self._lock:
            if generation == self._generation:
                self._status = replace(self._status, state=PairingState.CONNECTED)
                self._motion.connected(generation, self._clock())
        log.info("phone pairing: connected")

    async def _consume(self, generation: int, track: MediaStreamTrack) -> None:
        """Decode every frame (the decoder needs them all), queue them only while someone reads."""
        meter = RateMeter()
        while self._current(generation):
            try:
                received: object = await track.recv()  # pyright: ignore[reportUnknownVariableType]
            except MediaStreamError:
                break
            if not isinstance(received, VideoFrame):
                continue
            image = np.ascontiguousarray(received.to_ndarray(format="bgr24"), dtype=np.uint8)
            now = self._clock()
            ts = received.time if received.time is not None else now
            meter.push(now)
            with self._lock:
                if generation != self._generation:
                    break
                self._status = replace(
                    self._status,
                    width=int(image.shape[1]),
                    height=int(image.shape[0]),
                    fps=meter.fps,
                )
                consumer = self._consumer
                self._frame_id += 1
                frame_id = self._frame_id
                up = self._motion.up
            if frame_id % LOG_EVERY_FRAMES == 1 and meter.fps is not None:
                log.info(
                    "phone video: %dx%d at %.1f frames/s", image.shape[1], image.shape[0], meter.fps
                )
            if consumer is not None and not consumer[0].closed:
                put_latest(consumer[1], Frame(image, float(ts), now, SOURCE_ID, frame_id, up))
        self._on_ended(generation, failed=False)

    def _on_sensor(self, generation: int, message: str | bytes) -> None:
        reading = parse_sensor(message)
        if reading is None:
            return
        with self._lock:
            self._motion.receive(generation, reading)  # ignored when stale

    def _on_ended(self, generation: int, failed: bool) -> None:
        with self._lock:
            if generation != self._generation:
                return
            if self._status.state in _LINKED:
                state = PairingState.FAILED if failed else PairingState.CLOSED
                error = ERROR_CONNECTION_FAILED if failed else ERROR_PHONE_DISCONNECTED
                self._status = replace(self._status, state=state, error=error)
                log.warning(
                    "phone pairing: %s", "connection failed" if failed else "phone disconnected"
                )
            self._end_consumer()

    def _end_consumer(self) -> None:
        """Wake the reader so the live runner ends instead of waiting forever. Lock held."""
        if self._consumer is not None:
            put_latest(self._consumer[1], _END)
            self._consumer = None
