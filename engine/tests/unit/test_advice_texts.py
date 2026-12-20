"""Every code the advice engine sends has a French text in the interface."""

from __future__ import annotations

import json
from enum import StrEnum
from pathlib import Path

import pytest
from openbikefit.domain import symptoms as sym
from openbikefit.domain.advice import KNOWLEDGE, Adjust
from openbikefit.domain.fit import Area

FR = Path(__file__).parents[3] / "apps" / "desktop" / "src" / "i18n" / "fr.json"


@pytest.fixture(scope="module")
def texts() -> dict[str, dict[str, str]]:
    if not FR.is_file():
        pytest.skip("interface texts not in this checkout")
    data: dict[str, dict[str, dict[str, str]]] = json.loads(FR.read_text(encoding="utf-8"))
    return data["fit"]


@pytest.mark.parametrize(
    ("key", "enum"),
    [
        ("adjust", Adjust),
        ("area", Area),
        ("zone", sym.Zone),
        ("side", sym.BodySide),
        ("trigger", sym.Trigger),
        ("redFlag", sym.RedFlag),
        ("change", sym.RecentChange),
    ],
)
def test_enum_texts(texts: dict[str, dict[str, str]], key: str, enum: type[StrEnum]) -> None:
    assert set(texts[key]) == {e.value for e in enum}


def test_cause_texts(texts: dict[str, dict[str, str]]) -> None:
    assert set(texts["cause"]) == {c.code for causes in KNOWLEDGE.values() for c in causes}
