"""Synthetic rider pedalling in profile: ground truth for tests and the "fake camera" dev mode.

Pure geometry (numpy only). The filmed leg is exact; the far leg is half a turn out of phase and
reported with a low confidence, as a real model would see it behind the bike.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, replace

import numpy as np
from numpy.typing import NDArray

from openbikefit.domain.kinematics import Track
from openbikefit.domain.skeleton import LEGS, NUM_KEYPOINTS, Kp, Pose, Side

FloatArray = NDArray[np.float64]

FAR_SIDE_CONFIDENCE = 0.3
NEAR_SIDE_CONFIDENCE = 0.95


@dataclass(frozen=True, slots=True)
class RiderGeometry:
    """Lengths in pixels; image y points down. The rider faces +x when ``facing`` is 1."""

    hip: tuple[float, float] = (500.0, 400.0)
    bottom_bracket: tuple[float, float] = (650.0, 1060.0)
    thigh: float = 420.0
    shin: float = 410.0
    crank: float = 170.0
    ankle_above_pedal: float = 60.0
    foot_forward: float = 110.0
    heel_back: float = 60.0
    torso: float = 520.0
    back_angle_deg: float = 40.0
    upper_arm: float = 280.0
    forearm: float = 260.0
    elbow_flexion_deg: float = 20.0
    shoulder_angle_deg: float = 80.0  # upper arm below the torso line
    facing: int = 1


def scaled(g: RiderGeometry, factor: float) -> RiderGeometry:
    """The same rider drawn ``factor`` times bigger (angles unchanged)."""
    return replace(
        g,
        hip=(g.hip[0] * factor, g.hip[1] * factor),
        bottom_bracket=(g.bottom_bracket[0] * factor, g.bottom_bracket[1] * factor),
        thigh=g.thigh * factor,
        shin=g.shin * factor,
        crank=g.crank * factor,
        ankle_above_pedal=g.ankle_above_pedal * factor,
        foot_forward=g.foot_forward * factor,
        heel_back=g.heel_back * factor,
        torso=g.torso * factor,
        upper_arm=g.upper_arm * factor,
        forearm=g.forearm * factor,
    )


@dataclass(frozen=True, slots=True)
class Motion:
    cadence_rpm: float = 90.0
    phase0_rad: float = 0.0
    noise_px: float = 0.0
    seed: int = 0


def _knee(hip: FloatArray, ankle: FloatArray, thigh: float, shin: float, facing: int) -> FloatArray:
    """Intersection of the thigh and shin circles; the knee points forward."""
    d = float(np.linalg.norm(ankle - hip))
    d = min(d, thigh + shin - 1e-6)
    a = (thigh * thigh - shin * shin + d * d) / (2.0 * d)
    h = math.sqrt(max(thigh * thigh - a * a, 0.0))
    u = (ankle - hip) / d
    base = hip + a * u
    perp = np.array([-u[1], u[0]])
    cand = (base + h * perp, base - h * perp)
    return cand[0] if (cand[0][0] - cand[1][0]) * facing > 0 else cand[1]


def _leg(g: RiderGeometry, angle: float) -> dict[str, FloatArray]:
    hip = np.array(g.hip)
    bb = np.array(g.bottom_bracket)
    pedal = bb + g.crank * np.array([math.cos(angle) * g.facing, math.sin(angle)])
    ankle = pedal + np.array([0.0, -g.ankle_above_pedal])
    knee = _knee(hip, ankle, g.thigh, g.shin, g.facing)
    toe = ankle + np.array([g.foot_forward * g.facing, g.ankle_above_pedal * 0.6])
    heel = ankle + np.array([-g.heel_back * g.facing, g.ankle_above_pedal * 0.3])
    return {"hip": hip, "knee": knee, "ankle": ankle, "toe": toe, "heel": heel}


def _upper_body(g: RiderGeometry) -> dict[str, FloatArray]:
    hip = np.array(g.hip)
    back = math.radians(g.back_angle_deg)
    shoulder = hip + g.torso * np.array([math.cos(back) * g.facing, -math.sin(back)])
    arm_dir = back - math.radians(g.shoulder_angle_deg)
    elbow = shoulder + g.upper_arm * np.array([math.cos(arm_dir) * g.facing, -math.sin(arm_dir)])
    fore_dir = arm_dir + math.radians(g.elbow_flexion_deg)
    wrist = elbow + g.forearm * np.array([math.cos(fore_dir) * g.facing, -math.sin(fore_dir)])
    ear = shoulder + np.array([60.0 * g.facing, -90.0])
    nose = ear + np.array([45.0 * g.facing, 10.0])
    return {"shoulder": shoulder, "elbow": elbow, "wrist": wrist, "ear": ear, "nose": nose}


def pose_at(t: float, g: RiderGeometry, m: Motion, near: Side = "left") -> Pose:
    """Exact pose at time ``t`` (seconds)."""
    angle = m.phase0_rad + 2.0 * math.pi * m.cadence_rpm / 60.0 * t
    far: Side = "right" if near == "left" else "left"
    xy = np.full((NUM_KEYPOINTS, 2), np.nan)
    conf = np.zeros(NUM_KEYPOINTS)
    upper = _upper_body(g)
    sides: tuple[tuple[Side, float, float], ...] = (
        (near, 0.0, NEAR_SIDE_CONFIDENCE),
        (far, math.pi, FAR_SIDE_CONFIDENCE),
    )
    for side, phase, c in sides:
        ids = LEGS[side]
        leg = _leg(g, angle + phase)
        for name, kp in (
            ("hip", ids.hip),
            ("knee", ids.knee),
            ("ankle", ids.ankle),
            ("toe", ids.toe),
            ("heel", ids.heel),
        ):
            xy[kp], conf[kp] = leg[name], c
        for name, kp in (
            ("shoulder", ids.shoulder),
            ("elbow", ids.elbow),
            ("wrist", ids.wrist),
            ("ear", ids.ear),
        ):
            xy[kp], conf[kp] = upper[name], c
    xy[Kp.NOSE], conf[Kp.NOSE] = upper["nose"], NEAR_SIDE_CONFIDENCE
    return Pose(xy=xy, conf=conf)


def knee_flexion_at_bdc(g: RiderGeometry) -> float:
    """Exact minimal knee flexion over a turn (bottom dead centre), sampled finely."""
    angles = np.linspace(0.0, 2.0 * math.pi, 3600, endpoint=False)
    best = 180.0
    for a in angles:
        leg = _leg(g, float(a))
        ba, bc = leg["hip"] - leg["knee"], leg["ankle"] - leg["knee"]
        cos = float(np.dot(ba, bc) / (np.linalg.norm(ba) * np.linalg.norm(bc)))
        best = min(best, 180.0 - math.degrees(math.acos(max(-1.0, min(1.0, cos)))))
    return best


def track(
    duration_s: float,
    fps: float,
    g: RiderGeometry | None = None,
    m: Motion | None = None,
    near: Side = "left",
    fps_jitter: float = 0.0,
) -> Track:
    """A track sampled at ``fps``; ``fps_jitter`` (0-1) makes the frame rate variable."""
    g = g or RiderGeometry()
    m = m or Motion()
    rng = np.random.default_rng(m.seed)
    n = int(duration_s * fps)
    steps = (1.0 / fps) * (1.0 + fps_jitter * rng.uniform(-0.5, 0.5, n))
    ts = np.cumsum(steps) - steps[0]
    poses: list[Pose] = []
    for t in ts:
        p = pose_at(float(t), g, m, near)
        if m.noise_px > 0:
            p = Pose(xy=p.xy + rng.normal(0.0, m.noise_px, p.xy.shape), conf=p.conf)
        poses.append(p)
    return Track.from_poses([float(t) for t in ts], poses)
