"""Fan-out of engine messages to WebSocket clients, safe to call from any thread.

Two channels (ARCHITECTURE.md §7): events are never dropped (unbounded queue per client);
preview frames may be (a small queue per client, the oldest frame is discarded).
"""

from __future__ import annotations

import asyncio
import contextlib
import threading

PREVIEW_QUEUE_SIZE = 2


class Hub[T]:
    def __init__(self, maxsize: int = 0) -> None:
        self._maxsize = maxsize
        self._clients: set[asyncio.Queue[T]] = set()
        self._loop: asyncio.AbstractEventLoop | None = None
        self._lock = threading.Lock()

    def bind(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop

    @property
    def clients(self) -> int:
        with self._lock:
            return len(self._clients)

    def subscribe(self) -> asyncio.Queue[T]:
        queue: asyncio.Queue[T] = asyncio.Queue(self._maxsize)
        with self._lock:
            self._clients.add(queue)
        return queue

    def unsubscribe(self, queue: asyncio.Queue[T]) -> None:
        with self._lock:
            self._clients.discard(queue)

    def publish(self, item: T) -> None:
        loop = self._loop
        if loop is None or loop.is_closed():
            return
        with self._lock:
            targets = list(self._clients)
        for q in targets:
            loop.call_soon_threadsafe(self._put, q, item)

    @staticmethod
    def _put(queue: asyncio.Queue[T], item: T) -> None:
        if queue.maxsize and queue.full():
            with contextlib.suppress(asyncio.QueueEmpty):
                queue.get_nowait()
        queue.put_nowait(item)
