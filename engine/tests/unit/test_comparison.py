from __future__ import annotations

import json
import math
from datetime import UTC, datetime, timedelta

import pytest
from hypothesis import given
from hypothesis import strategies as st
from openbikefit.application.use_cases.sessions import CaptureDetail, SessionDetail
from openbikefit.domain.camera import CameraSetup
from openbikefit.domain.comparison import (
    MEASUREMENT_FLOOR_DEG,
    MetricStats,
    asymmetry,
    compare,
    difference,
)
from openbikefit.domain.entities import (
    AnalysisRecord,
    Capture,
    Session,
    View,
    adjustment,
    clean_name,
    clean_title,
    validate_settings,
)
from openbikefit.domain.errors import InvalidSettingsError

T0 = datetime(2026, 12, 20, tzinfo=UTC)


def test_small_changes_are_not_notable() -> None:
    d = difference("knee_bdc_flexion", MetricStats(38.0, 1.0, 20), MetricStats(40.0, 1.0, 20))
    assert d is not None
    assert d.change == pytest.approx(2.0)
    assert d.threshold == MEASUREMENT_FLOOR_DEG
    assert not d.notable


def test_large_changes_are_notable() -> None:
    d = difference("knee_bdc_flexion", MetricStats(45.0, 1.0, 20), MetricStats(38.0, 1.0, 20))
    assert d is not None
    assert d.notable
    assert d.change == pytest.approx(-7.0)


def test_noisy_measurements_raise_the_threshold() -> None:
    d = difference("x", MetricStats(30.0, 12.0, 4), MetricStats(37.0, 12.0, 4))
    assert d is not None
    assert d.threshold == pytest.approx(2 * math.hypot(6.0, 6.0))
    assert not d.notable


def test_each_unit_has_its_own_floor_and_units_never_mix() -> None:
    mm = MetricStats(10.0, math.nan, 40, "mm")
    d = difference("hip_vertical_travel", mm, MetricStats(14.0, math.nan, 40, "mm"))
    assert d is not None
    assert (d.unit, d.threshold, d.notable) == ("mm", 5.0, False)
    assert difference("hip_vertical_travel", mm, MetricStats(3.0, math.nan, 40, "%")) is None


def test_unmeasured_sides_are_skipped() -> None:
    assert difference("x", MetricStats(math.nan, 1, 10), MetricStats(30, 1, 10)) is None
    assert compare({"a": MetricStats(1, 1, 5)}, {"b": MetricStats(1, 1, 5)}) == []


@given(st.floats(0, 180), st.floats(0, 180), st.floats(0.01, 20), st.integers(2, 200))
def test_difference_is_antisymmetric(a: float, b: float, sd: float, n: int) -> None:
    ab = difference("x", MetricStats(a, sd, n), MetricStats(b, sd, n))
    ba = difference("x", MetricStats(b, sd, n), MetricStats(a, sd, n))
    assert ab is not None
    assert ba is not None
    assert ab.change == pytest.approx(-ba.change)
    assert ab.notable == ba.notable
    assert ab.threshold >= MEASUREMENT_FLOOR_DEG


def test_asymmetry_only_compares_one_leg_metrics() -> None:
    left = {"knee_bdc_flexion": MetricStats(35, 1, 20), "back_angle": MetricStats(40, 1, 20)}
    right = {"knee_bdc_flexion": MetricStats(42, 1, 20), "back_angle": MetricStats(48, 1, 20)}
    (knee,) = asymmetry(left, right)
    assert knee.metric == "knee_bdc_flexion"
    assert knee.change == pytest.approx(7.0)
    assert knee.notable


def _capture(side: str, knee: float, minutes: int) -> CaptureDetail:
    created = T0 + timedelta(minutes=minutes)
    capture = Capture(f"c{side}{minutes}", "s", View(side), CameraSetup("x", 1, 1, 30), created)
    result = {"side": side, "metrics": {"knee_bdc_flexion": {"median": knee, "sd": 1, "n": 20}}}
    record = AnalysisRecord("a", "t", "p", "1", created, json.dumps(result))
    return CaptureDetail(capture, False, (), (record,))


def test_session_asymmetry_uses_the_latest_capture_of_each_side() -> None:
    session = Session("s", T0)
    one_side = SessionDetail(session, (_capture("left", 35, 0),))
    assert one_side.asymmetry == []
    both = SessionDetail(
        session,
        (_capture("left", 30, 0), _capture("right", 41, 1), _capture("left", 36, 2)),
    )
    (knee,) = both.asymmetry
    assert (knee.before, knee.after) == (36, 41)


def test_settings_validation_and_adjustment() -> None:
    assert validate_settings({"saddle_height": 720.0}) == {"saddle_height": 720.0}
    for bad in ({"colour": 1.0}, {"saddle_height": math.nan}, {"stem_length": 1e6}):
        with pytest.raises(InvalidSettingsError):
            validate_settings(bad)
    before = {"saddle_height": 720.0, "stem_length": 100.0}
    after = {"saddle_height": 726.0, "stem_length": 100.0}
    assert adjustment(before, after) == {"saddle_height": 6}


def test_clean_title_and_name() -> None:
    assert clean_title(None) is None
    assert clean_title("   ") is None  # blank: back to the default title
    assert clean_title("  Prolongateurs  aéro ") == "Prolongateurs aéro"
    assert clean_title("x" * 80) == "x" * 80
    with pytest.raises(InvalidSettingsError):
        clean_title("x" * 81)
    assert clean_name("  Route   carbone ") == "Route carbone"
    for bad in ("  ", "x" * 81):
        with pytest.raises(InvalidSettingsError):
            clean_name(bad)
