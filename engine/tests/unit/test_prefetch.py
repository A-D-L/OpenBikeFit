from __future__ import annotations

import threading
from collections.abc import Iterator
from itertools import count, islice

import pytest
from openbikefit.application.prefetch import prefetch


def alive() -> bool:
    return any(t.name == "obf-decode" for t in threading.enumerate())


def test_items_keep_their_order() -> None:
    assert list(prefetch(iter(range(100)), size=3)) == list(range(100))
    assert not alive()


def test_an_error_of_the_source_is_raised_after_the_items_before_it() -> None:
    def broken() -> Iterator[int]:
        yield 1
        raise OSError("unreadable")

    items = prefetch(broken())
    assert next(items) == 1
    with pytest.raises(OSError, match="unreadable"):
        next(items)
    assert not alive()


def test_closing_early_stops_the_thread() -> None:
    items = prefetch(count(), size=2)
    assert list(islice(items, 3)) == [0, 1, 2]
    items.close()
    assert not alive()
