import numpy as np
from openbikefit import simulation
from openbikefit.domain.framing import FramingIssue, assess_framing
from openbikefit.domain.skeleton import LEGS, Pose

W, H = 1600, 1200


def _pose(scale: float = 1.0) -> Pose:
    g = simulation.scaled(simulation.RiderGeometry(), scale)
    return simulation.pose_at(0.3, g, simulation.Motion())


def test_well_framed_rider_has_no_issue() -> None:
    report = assess_framing(_pose(), "left", W, H)
    assert report.ok, report.issues
    assert report.leg_height_ratio > 0.35


def test_no_rider() -> None:
    assert assess_framing(None, None, W, H).issues == (FramingIssue.NO_RIDER,)


def test_small_rider_asks_to_move_closer() -> None:
    report = assess_framing(_pose(0.4), "left", W, H)
    assert FramingIssue.RIDER_TOO_SMALL in report.issues


def test_rider_cut_by_the_frame() -> None:
    pose = _pose()
    shifted = Pose(xy=pose.xy + np.array([W * 0.5, 0.0]), conf=pose.conf)
    assert FramingIssue.TOO_CLOSE_TO_EDGE in assess_framing(shifted, "left", W, H).issues


def test_hidden_joint() -> None:
    pose = _pose()
    conf = pose.conf.copy()
    conf[LEGS["left"].wrist] = 0.1
    report = assess_framing(Pose(xy=pose.xy, conf=conf), "left", W, H)
    assert report.issues == (FramingIssue.JOINTS_HIDDEN,)


def test_camera_turned_towards_the_rider() -> None:
    pose = _pose()
    xy = pose.xy.copy()
    conf = pose.conf.copy()
    xy[LEGS["right"].hip] = xy[LEGS["left"].hip] + np.array([120.0, 0.0])
    conf[LEGS["right"].hip] = 0.9
    report = assess_framing(Pose(xy=xy, conf=conf), "left", W, H)
    assert FramingIssue.CAMERA_NOT_SIDE_ON in report.issues
