"""Decode the next frames while the current one is being analysed."""

from __future__ import annotations

import queue
import threading
from collections.abc import Generator, Iterator

PREFETCH_FRAMES = 8  # bounds the memory held: about 20 MB in 720p
_POLL_S = 0.1


class _End:
    def __init__(self, error: Exception | None = None) -> None:
        self.error = error


def prefetch[T](items: Iterator[T], size: int = PREFETCH_FRAMES) -> Generator[T]:
    """``items``, pulled ahead by a thread. Close the generator before closing the source.

    An error of the source is raised at its place; closing early stops the thread.
    """
    ready: queue.Queue[T | _End] = queue.Queue(maxsize=size)
    stop = threading.Event()

    def put(item: T | _End) -> None:
        while not stop.is_set():
            try:
                ready.put(item, timeout=_POLL_S)
                return
            except queue.Full:
                continue

    def pull() -> None:
        try:
            for item in items:
                put(item)
                if stop.is_set():
                    return
        except Exception as e:  # handed to the consumer, which raises it
            put(_End(e))
        else:
            put(_End())

    thread = threading.Thread(target=pull, name="obf-decode", daemon=True)
    thread.start()
    try:
        while True:
            item = ready.get()
            if isinstance(item, _End):
                if item.error is not None:
                    raise item.error
                return
            yield item
    finally:
        stop.set()
        thread.join()
