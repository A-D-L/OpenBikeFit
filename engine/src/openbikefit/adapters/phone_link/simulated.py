"""Simulated phone (``--simulated``): the pairing flow without a relay, a phone or a network.

The "phone" connects a moment after the QR code is shown and films the synthetic rider, so the
interface can be developed and tested end to end.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from dataclasses import replace

from openbikefit.adapters.capture.sources import SyntheticSource
from openbikefit.application.ports import (
    FrameSource,
    MotionState,
    PairingState,
    PairingStatus,
    PairingTicket,
)
from openbikefit.domain.errors import PhoneNotConnectedError

CONNECT_AFTER_S = 1.5
ROOM_TTL_S = 300.0
SIMULATED_ROOM = "simulated-room-00000000"
SIMULATED_LINK = "https://camera.invalid/v1/camera/#room=simulated"


class SimulatedPairing:
    def __init__(
        self,
        connect_after_s: float = CONNECT_AFTER_S,
        source: Callable[[], FrameSource] = SyntheticSource,
        wall: Callable[[], float] = time.time,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._connect_after_s = connect_after_s
        self._make_source = source
        self._wall = wall
        self._clock = clock
        self._lock = threading.Lock()
        self._status = PairingStatus(PairingState.IDLE)
        self._started_at: float | None = None

    def start(self) -> PairingStatus:
        with self._lock:
            if self._advance().state is PairingState.CONNECTED:
                return self._status  # kept, like the real phone link
            ticket = PairingTicket(SIMULATED_LINK, SIMULATED_ROOM, self._wall() + ROOM_TTL_S)
            self._status = PairingStatus(PairingState.WAITING, ticket)
            self._started_at = self._clock()
            return self._status

    def status(self) -> PairingStatus:
        with self._lock:
            return self._advance()

    def source(self) -> FrameSource:
        with self._lock:
            if self._advance().state is not PairingState.CONNECTED:
                raise PhoneNotConnectedError("no phone is connected")
        return self._make_source()

    def stop(self) -> PairingStatus:
        with self._lock:
            if self._status.state is not PairingState.IDLE:
                self._status = replace(
                    self._status, state=PairingState.CLOSED, error=None, motion=None, roll_deg=None
                )
            self._started_at = None
            return self._status

    def close(self) -> None:
        self.stop()

    def _advance(self) -> PairingStatus:
        """Lock held: the simulated phone joins ``connect_after_s`` after the start."""
        started = self._started_at
        if (
            started is not None
            and self._status.state is PairingState.WAITING
            and self._clock() - started >= self._connect_after_s
        ):
            info = self._make_source().info
            self._status = replace(
                self._status,
                state=PairingState.CONNECTED,
                width=info.width,
                height=info.height,
                fps=info.fps,
                # The synthetic rider is filmed level: the normal path of the phone's vertical.
                motion=MotionState.OK,
                roll_deg=0.0,
            )
        return self._status
