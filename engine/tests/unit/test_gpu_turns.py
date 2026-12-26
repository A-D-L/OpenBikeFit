"""The live preview and the analysis never compute on the GPU together (issue #67)."""

from __future__ import annotations

import threading
import time
from pathlib import Path
from typing import Any

from openbikefit.adapters.inference.providers import CPU, DIRECTML
from openbikefit.adapters.inference.turns import STAND_ASIDE_S, GpuTurns

MODEL = Path("model.onnx")


class Card:
    """A graphics card that notices two computations at once."""

    def __init__(self) -> None:
        self.busy = 0
        self.worst = 0
        self.lock = threading.Lock()

    def work(self) -> None:
        with self.lock:
            self.busy += 1
            self.worst = max(self.worst, self.busy)
        time.sleep(0.002)
        with self.lock:
            self.busy -= 1


class Session:
    def __init__(self, card: Card, provider: str) -> None:
        self.card, self.provider = card, provider

    def get_providers(self) -> list[str]:
        return [self.provider, CPU]

    def run(self, outputs: Any, feeds: Any) -> str:
        self.card.work()
        return "result"


def test_two_sessions_never_run_together() -> None:
    card, turns = Card(), GpuTurns()

    def make(path: Path, providers: list[str]) -> Session:
        card.work()  # opening one also uses the card
        return Session(card, providers[0])

    def use(analysis: bool) -> None:
        session = turns.sessions(make, analysis=analysis)(MODEL, [DIRECTML, CPU])
        for _ in range(30):
            assert session.run(None, {}) == "result"

    threads = [threading.Thread(target=use, args=(a,)) for a in (True, False, False)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert card.worst == 1


def test_sessions_on_the_cpu_do_not_wait() -> None:
    card, turns = Card(), GpuTurns()

    def fallen_back(path: Path, providers: list[str]) -> Session:
        return Session(card, CPU)

    for providers in ([CPU], [DIRECTML, CPU]):
        session = turns.sessions(fallen_back, analysis=True)(MODEL, providers)
        assert isinstance(session, Session)


def test_the_live_stands_aside_for_an_analysis_then_comes_back() -> None:
    now = [100.0]
    turns = GpuTurns(clock=lambda: now[0])
    assert turns.live_may_run()

    def make(path: Path, providers: list[str]) -> Session:
        return Session(Card(), DIRECTML)

    turns.sessions(make, analysis=False)(MODEL, [DIRECTML]).run(None, {})
    assert turns.live_may_run()  # its own work does not stop it
    session = turns.sessions(make, analysis=True)(MODEL, [DIRECTML])
    assert not turns.live_may_run()
    now[0] += STAND_ASIDE_S / 2
    session.run(None, {})
    now[0] += STAND_ASIDE_S / 2 + 0.1
    assert not turns.live_may_run()  # counted from the last use
    now[0] += STAND_ASIDE_S
    assert turns.live_may_run()  # the analysis is over, or paused
