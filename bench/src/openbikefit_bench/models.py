"""Pose model adapters. Each returns the canonical schema, in source-image pixels.

Pre- and post-processing follow rtmlib (Apache-2.0) for the OpenMMLab ONNX exports.
Input/output tensor layouts are checked when a model is loaded; adjust here if an export differs.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Protocol

import cv2
import numpy as np
from numpy.typing import NDArray

from openbikefit_bench.keypoints import Pose, empty_pose, to_canonical
from openbikefit_bench.runtime import Device, session
from openbikefit_bench.video import Image

FloatArray = NDArray[np.float32]

IMAGENET_MEAN = np.array([123.675, 116.28, 103.53], dtype=np.float32)
IMAGENET_STD = np.array([58.395, 57.12, 57.375], dtype=np.float32)
LETTERBOX_PAD = 114
BBOX_PADDING = 1.25
DET_SCORE_MIN = 0.3
# Re-run the person detector every N frames; in between, track the box from the last pose.
DETECT_EVERY = 15
TRACK_CONF_MIN = 0.3


class PoseModel(Protocol):
    name: str
    schema: str

    def __call__(self, image: Image) -> Pose: ...


# --- helpers ---------------------------------------------------------------------------------


def letterbox(image: Image, size: tuple[int, int]) -> tuple[FloatArray, float]:
    """Resize keeping the aspect ratio, pad to ``size`` (w, h). Returns NCHW float and ratio."""
    w, h = size
    ratio = min(w / image.shape[1], h / image.shape[0])
    resized = cv2.resize(image, (int(image.shape[1] * ratio), int(image.shape[0] * ratio)))
    canvas = np.full((h, w, 3), LETTERBOX_PAD, dtype=np.uint8)
    canvas[: resized.shape[0], : resized.shape[1]] = resized
    return canvas.transpose(2, 0, 1)[None].astype(np.float32), ratio


def largest_box(boxes: NDArray[np.floating]) -> NDArray[np.float64] | None:
    if boxes.size == 0:
        return None
    areas = (boxes[:, 2] - boxes[:, 0]) * (boxes[:, 3] - boxes[:, 1])
    return boxes[int(np.argmax(areas)), :4].astype(np.float64)


def box_from_pose(pose: Pose) -> NDArray[np.float64] | None:
    ok = pose.conf >= TRACK_CONF_MIN
    if ok.sum() < 4:
        return None
    pts = pose.xy[ok]
    return np.array([*pts.min(axis=0), *pts.max(axis=0)])


# --- person detector -------------------------------------------------------------------------


class YoloxDetector:
    """YOLOX end-to-end ONNX export (dets: [1, N, 5], labels: [1, N]). Person class only."""

    def __init__(self, path: str, device: Device, input_size: tuple[int, int] = (640, 640)):
        self.sess = session(path, device)
        self.input_name = self.sess.get_inputs()[0].name
        self.size = input_size

    def __call__(self, image: Image) -> NDArray[np.float64] | None:
        blob, ratio = letterbox(image, self.size)
        outputs = self.sess.run(None, {self.input_name: blob})
        dets = np.asarray(outputs[0])[0]
        labels = np.asarray(outputs[1])[0] if len(outputs) > 1 else np.zeros(len(dets))
        keep = (dets[:, 4] >= DET_SCORE_MIN) & (labels == 0)
        return largest_box(dets[keep, :4] / ratio)


# --- RTMPose (top-down, SimCC head) ----------------------------------------------------------


def affine_crop(
    image: Image, box: NDArray[np.float64], size: tuple[int, int]
) -> tuple[Image, NDArray[np.float64], NDArray[np.float64]]:
    """Crop ``box`` (x1, y1, x2, y2), padded and fitted to the model aspect ratio."""
    w, h = size
    center = np.array([(box[0] + box[2]) / 2, (box[1] + box[3]) / 2])
    scale = np.array([box[2] - box[0], box[3] - box[1]]) * BBOX_PADDING
    aspect = w / h
    if scale[0] > scale[1] * aspect:
        scale[1] = scale[0] / aspect
    else:
        scale[0] = scale[1] * aspect
    src = np.float32(
        [center - scale / 2, center + [scale[0] / 2, -scale[1] / 2], center + scale / 2]
    )
    dst = np.float32([[0, 0], [w, 0], [w, h]])
    matrix = cv2.getAffineTransform(src, dst)
    crop = cv2.warpAffine(image, matrix, (w, h), flags=cv2.INTER_LINEAR)
    return crop, center, scale


@dataclass
class RTMPose:
    name: str
    schema: str
    pose_path: str
    detector: YoloxDetector
    device: Device
    input_size: tuple[int, int] = (192, 256)  # (w, h)
    simcc_split: float = 2.0
    detect_every: int = DETECT_EVERY  # 1 = detect on every image (independent images)

    def __post_init__(self) -> None:
        self.sess = session(self.pose_path, self.device)
        self.input_name = self.sess.get_inputs()[0].name
        self._frame = 0
        self._box: NDArray[np.float64] | None = None
        self.last_detect_s = 0.0

    def _next_box(self, image: Image) -> NDArray[np.float64] | None:
        self.last_detect_s = 0.0
        if self._box is None or self._frame % self.detect_every == 0:
            start = time.perf_counter()
            self._box = self.detector(image)
            self.last_detect_s = time.perf_counter() - start
        self._frame += 1
        return self._box

    def __call__(self, image: Image) -> Pose:
        box = self._next_box(image)
        if box is None:
            return empty_pose()
        crop, center, scale = affine_crop(image, box, self.input_size)
        rgb = crop[:, :, ::-1].astype(np.float32)
        blob = ((rgb - IMAGENET_MEAN) / IMAGENET_STD).transpose(2, 0, 1)[None]
        simcc_x, simcc_y = self.sess.run(None, {self.input_name: blob})
        x = np.argmax(simcc_x[0], axis=1) / self.simcc_split
        y = np.argmax(simcc_y[0], axis=1) / self.simcc_split
        score = np.minimum(simcc_x[0].max(axis=1), simcc_y[0].max(axis=1))
        w, h = self.input_size
        pts = np.stack([x / w, y / h], axis=1) * scale + center - scale / 2
        pose = to_canonical(pts, score, self.schema)
        tracked = box_from_pose(pose)
        if tracked is not None:
            self._box = tracked
        return pose


# --- RTMO (one stage) ------------------------------------------------------------------------


@dataclass
class RTMO:
    name: str
    path: str
    device: Device
    schema: str = "coco17"
    input_size: tuple[int, int] = (640, 640)

    def __post_init__(self) -> None:
        self.sess = session(self.path, self.device)
        self.input_name = self.sess.get_inputs()[0].name

    def __call__(self, image: Image) -> Pose:
        blob, ratio = letterbox(image, self.input_size)
        dets, kpts = self.sess.run(None, {self.input_name: blob})
        dets, kpts = np.asarray(dets)[0], np.asarray(kpts)[0]
        keep = dets[:, 4] >= DET_SCORE_MIN
        if not keep.any():
            return empty_pose()
        boxes = dets[keep, :4]
        i = int(np.argmax((boxes[:, 2] - boxes[:, 0]) * (boxes[:, 3] - boxes[:, 1])))
        person = kpts[keep][i]
        return to_canonical(person[:, :2] / ratio, person[:, 2], self.schema)


# --- MediaPipe Pose Landmarker ---------------------------------------------------------------


class MediaPipePose:
    """MediaPipe Tasks Pose Landmarker. VIDEO mode tracks between frames; IMAGE mode does not."""

    schema = "blazepose33"

    def __init__(self, name: str, task_path: str, video: bool = True):
        from mediapipe.tasks.python import BaseOptions
        from mediapipe.tasks.python.vision import (
            PoseLandmarker,
            PoseLandmarkerOptions,
            RunningMode,
        )

        self.name = name
        options = PoseLandmarkerOptions(
            base_options=BaseOptions(model_asset_path=task_path),
            running_mode=RunningMode.VIDEO if video else RunningMode.IMAGE,
            num_poses=1,
        )
        self.landmarker = PoseLandmarker.create_from_options(options)
        self.video = video
        self._ts_ms = 0

    def __call__(self, image: Image) -> Pose:
        import mediapipe as mp

        rgb = mp.Image(
            image_format=mp.ImageFormat.SRGB, data=np.ascontiguousarray(image[:, :, ::-1])
        )
        if self.video:
            self._ts_ms += 33  # must increase strictly; real timestamps live in the Track
            result = self.landmarker.detect_for_video(rgb, self._ts_ms)
        else:
            result = self.landmarker.detect(rgb)
        if not result.pose_landmarks:
            return empty_pose()
        h, w = image.shape[:2]
        lms = result.pose_landmarks[0]
        pts = np.array([[lm.x * w, lm.y * h] for lm in lms])
        vis = np.array([lm.visibility for lm in lms])
        return to_canonical(pts, vis, self.schema)
