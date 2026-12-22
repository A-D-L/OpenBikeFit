"""Index in each model's own output for every canonical keypoint (ARCHITECTURE.md §6)."""

from __future__ import annotations

from openbikefit.domain.skeleton import Kp

COCO17: dict[Kp, int] = {
    Kp.NOSE: 0,
    Kp.L_EAR: 3,
    Kp.R_EAR: 4,
    Kp.L_SHOULDER: 5,
    Kp.R_SHOULDER: 6,
    Kp.L_ELBOW: 7,
    Kp.R_ELBOW: 8,
    Kp.L_WRIST: 9,
    Kp.R_WRIST: 10,
    Kp.L_HIP: 11,
    Kp.R_HIP: 12,
    Kp.L_KNEE: 13,
    Kp.R_KNEE: 14,
    Kp.L_ANKLE: 15,
    Kp.R_ANKLE: 16,
}

MAPPINGS: dict[str, dict[Kp, int]] = {
    "coco17": COCO17,
    # Halpe-26: COCO-17 + head, neck, hip, big toes (20, 21), small toes, heels (24, 25).
    "halpe26": {**COCO17, Kp.L_TOE: 20, Kp.R_TOE: 21, Kp.L_HEEL: 24, Kp.R_HEEL: 25},
    # COCO-WholeBody-133: body 0-16, then feet 17-22.
    "wholebody133": {**COCO17, Kp.L_TOE: 17, Kp.L_HEEL: 19, Kp.R_TOE: 20, Kp.R_HEEL: 22},
    "blazepose33": {
        Kp.NOSE: 0,
        Kp.L_EAR: 7,
        Kp.R_EAR: 8,
        Kp.L_SHOULDER: 11,
        Kp.R_SHOULDER: 12,
        Kp.L_ELBOW: 13,
        Kp.R_ELBOW: 14,
        Kp.L_WRIST: 15,
        Kp.R_WRIST: 16,
        Kp.L_HIP: 23,
        Kp.R_HIP: 24,
        Kp.L_KNEE: 25,
        Kp.R_KNEE: 26,
        Kp.L_ANKLE: 27,
        Kp.R_ANKLE: 28,
        Kp.L_HEEL: 29,
        Kp.R_HEEL: 30,
        Kp.L_TOE: 31,
        Kp.R_TOE: 32,
    },
}
