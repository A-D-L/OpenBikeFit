# pyright: reportUnknownVariableType=false, reportUnknownArgumentType=false, reportUnknownMemberType=false
# (onnxruntime, cv2 and pyarrow ship no complete type information: untyped values stop here)
"""ONNX pose processors: RTMPose (top-down, with YOLOX detector and box tracking) and RTMO.

Pre- and post-processing follow rtmlib (Apache-2.0) for the OpenMMLab ONNX exports; they are
the ones validated by spike S7 (docs/spikes/S7-modeles-de-pose.md).
"""

from __future__ import annotations

import hashlib
import importlib
import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import cv2
import numpy as np
import onnxruntime as ort
from numpy.typing import NDArray

from openbikefit.adapters.inference.mappings import MAPPINGS
from openbikefit.adapters.inference.providers import CPU, DIRECTML, select_providers
from openbikefit.application.ports import AcceleratorLostError, Frame, ProcessorInfo
from openbikefit.domain.skeleton import Kp, Pose, SkeletonCapabilities, to_canonical

log = logging.getLogger(__name__)

Image = NDArray[np.uint8]
F32 = NDArray[np.float32]
Box = NDArray[np.float64]

IMAGENET_MEAN = np.array([123.675, 116.28, 103.53], dtype=np.float32)
IMAGENET_STD = np.array([58.395, 57.12, 57.375], dtype=np.float32)
LETTERBOX_PAD = 114
BBOX_PADDING = 1.25
DET_SCORE_MIN = 0.3
DETECT_EVERY = 15  # re-run the detector every N frames; track the box from the pose in between
TRACK_CONF_MIN = 0.3
TRACK_MIN_POINTS = 4
CPU_THREADS = 2


def file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(1 << 20):
            h.update(chunk)
    return h.hexdigest()


# onnxruntime's own exceptions (Fail, EPFail, DeviceReset…) derive from Exception, not from
# RuntimeError: they are listed by name, those missing from this version skipped.
ORT_ERROR_NAMES = (
    "Fail",
    "RuntimeException",
    "EPFail",
    "EngineError",
    "DeviceReset",
    "InvalidArgument",
    "InvalidGraph",
    "NotImplemented",
    "ModelLoadCanceled",
)
ort_state = importlib.import_module("onnxruntime.capi.onnxruntime_pybind11_state")
ORT_ERRORS: tuple[type[Exception], ...] = (
    RuntimeError,
    *(
        error
        for name in ORT_ERROR_NAMES
        if isinstance(error := getattr(ort_state, name, None), type)
        and issubclass(error, Exception)
    ),
)

SessionMaker = Callable[[Path, list[str]], Any]  # (model, providers) → InferenceSession


def make_session(
    path: Path, providers: list[str], threads: int = CPU_THREADS
) -> ort.InferenceSession:
    """A session on the preferred providers; back to the CPU if the accelerator fails."""
    try:
        session = _session(path, providers, threads)
    except ORT_ERRORS as e:  # a broken driver, no device, not enough video memory
        if providers == [CPU]:
            raise
        log.warning("accelerator %s failed (%s): falling back to the CPU", providers[0], e)
        return _session(path, [CPU], threads)
    log.info("%s on %s", path.name, session.get_providers()[0])
    return session


def _session(path: Path, providers: list[str], threads: int) -> ort.InferenceSession:
    options = ort.SessionOptions()
    options.intra_op_num_threads = threads
    options.inter_op_num_threads = 1
    options.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
    if DIRECTML in providers:
        options.enable_mem_pattern = False
        options.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
    return ort.InferenceSession(str(path), sess_options=options, providers=providers)


def run_session(session: Any, feeds: dict[str, Any]) -> list[Any]:
    """``session.run``; a failure of an accelerator becomes ``AcceleratorLostError``.

    A device removed or reset (driver restart, video memory exhausted) fails every later run
    too: the caller restarts the work on the CPU. Errors on the CPU are raised unchanged.
    """
    try:
        return list(session.run(None, feeds))
    except ORT_ERRORS as e:
        provider = str(session.get_providers()[0])
        if provider == CPU:
            raise
        raise AcceleratorLostError(provider, f"{type(e).__name__}: {e}") from e


def default_providers(preferred: tuple[str, ...] = (CPU,)) -> list[str]:
    return select_providers(preferred, ort.get_available_providers())


def letterbox(image: Image, size: tuple[int, int]) -> tuple[F32, float]:
    """Resize keeping the aspect ratio and pad to ``size`` (w, h). Returns NCHW float32, ratio."""
    w, h = size
    ratio = min(w / image.shape[1], h / image.shape[0])
    resized = cv2.resize(image, (int(image.shape[1] * ratio), int(image.shape[0] * ratio)))
    canvas = np.full((h, w, 3), LETTERBOX_PAD, dtype=np.uint8)
    canvas[: resized.shape[0], : resized.shape[1]] = resized
    return canvas.transpose(2, 0, 1)[None].astype(np.float32), ratio


def largest_box(boxes: NDArray[np.floating[Any]]) -> Box | None:
    if boxes.size == 0:
        return None
    areas = (boxes[:, 2] - boxes[:, 0]) * (boxes[:, 3] - boxes[:, 1])
    return boxes[int(np.argmax(areas)), :4].astype(np.float64)


def box_from_pose(pose: Pose) -> Box | None:
    ok = pose.conf >= TRACK_CONF_MIN
    if int(ok.sum()) < TRACK_MIN_POINTS:
        return None
    pts = pose.xy[ok]
    return np.array([*pts.min(axis=0), *pts.max(axis=0)], dtype=np.float64)


def affine_crop(image: Image, box: Box, size: tuple[int, int]) -> tuple[Image, Box, Box]:
    """Crop ``box`` (x1, y1, x2, y2), padded and fitted to the model's aspect ratio."""
    w, h = size
    center = np.array([(box[0] + box[2]) / 2, (box[1] + box[3]) / 2])
    scale = np.array([box[2] - box[0], box[3] - box[1]]) * BBOX_PADDING
    aspect = w / h
    if scale[0] > scale[1] * aspect:
        scale[1] = scale[0] / aspect
    else:
        scale[0] = scale[1] * aspect
    src = np.array(
        [center - scale / 2, center + np.array([scale[0] / 2, -scale[1] / 2]), center + scale / 2],
        dtype=np.float32,
    )
    dst = np.array([[0, 0], [w, 0], [w, h]], dtype=np.float32)
    matrix = cv2.getAffineTransform(src, dst)
    crop = cv2.warpAffine(image, matrix, (w, h), flags=cv2.INTER_LINEAR)
    return np.asarray(crop, dtype=np.uint8), center, scale


def decode_simcc(
    simcc_x: F32, simcc_y: F32, split: float, size: tuple[int, int], center: Box, scale: Box
) -> tuple[NDArray[np.float64], NDArray[np.float64]]:
    """SimCC head → keypoints in source pixels and scores (min of the two 1D maxima)."""
    x = np.argmax(simcc_x, axis=1) / split
    y = np.argmax(simcc_y, axis=1) / split
    score = np.minimum(simcc_x.max(axis=1), simcc_y.max(axis=1)).astype(np.float64)
    w, h = size
    pts = np.stack([x / w, y / h], axis=1) * scale + center - scale / 2
    return pts.astype(np.float64), score


class YoloxDetector:
    """YOLOX end-to-end export (dets [1, N, 5], labels [1, N]); person class only."""

    def __init__(
        self,
        path: Path,
        providers: list[str],
        input_size: tuple[int, int] = (640, 640),
        session_maker: SessionMaker = make_session,
    ):
        self._sess = session_maker(path, providers)
        self._input = self._sess.get_inputs()[0].name
        self._size = input_size

    @property
    def provider(self) -> str:
        return str(self._sess.get_providers()[0])

    def __call__(self, image: Image) -> Box | None:
        blob, ratio = letterbox(image, self._size)
        outputs = run_session(self._sess, {self._input: blob})
        dets = np.asarray(outputs[0])[0]
        labels = np.asarray(outputs[1])[0] if len(outputs) > 1 else np.zeros(len(dets))
        keep = (dets[:, 4] >= DET_SCORE_MIN) & (labels == 0)
        return largest_box(dets[keep, :4] / ratio)


@dataclass
class RTMPoseProcessor:
    model_id: str
    schema: str
    pose_path: Path
    detector: YoloxDetector
    providers: list[str]
    input_size: tuple[int, int] = (192, 256)  # (w, h)
    simcc_split: float = 2.0
    detect_every: int = DETECT_EVERY
    precision: str = "fp32"
    session_maker: SessionMaker = field(default=make_session, repr=False)

    def __post_init__(self) -> None:
        self._sess = self.session_maker(self.pose_path, self.providers)
        self._input = self._sess.get_inputs()[0].name
        self._sha = file_sha256(self.pose_path)
        self._mapping = MAPPINGS[self.schema]
        self._frames = 0
        self._box: Box | None = None

    @property
    def capabilities(self) -> SkeletonCapabilities:
        return frozenset(self._mapping)

    @property
    def session_providers(self) -> tuple[str, ...]:
        """The provider each session actually runs on: detector, then pose model."""
        return (self.detector.provider, str(self._sess.get_providers()[0]))

    @property
    def info(self) -> ProcessorInfo:
        # The factory rebuilds on the CPU when the two differ: either names both.
        return ProcessorInfo(self.model_id, self._sha, self.session_providers[1], self.precision)

    def reset(self) -> None:
        self._frames = 0
        self._box = None

    def process(self, frame: Frame) -> Pose | None:
        image = frame.image
        if self._box is None or self._frames % self.detect_every == 0:
            self._box = self.detector(image)
        self._frames += 1
        if self._box is None:
            return None
        pose = self.pose_in(frame, self._box)
        tracked = box_from_pose(pose)
        if tracked is not None:
            self._box = tracked
        return pose

    def locate(self, image: Image) -> Box | None:
        """The rider's box, from the detector alone (``RiderLocator``)."""
        return self.detector(image)

    def pose_in(self, frame: Frame, box: Box) -> Pose:
        """The pose read in ``box``, whatever is being tracked (``RiderLocator``)."""
        crop, center, scale = affine_crop(frame.image, box, self.input_size)
        rgb = crop[:, :, ::-1].astype(np.float32)
        blob = ((rgb - IMAGENET_MEAN) / IMAGENET_STD).transpose(2, 0, 1)[None]
        simcc_x, simcc_y = run_session(self._sess, {self._input: blob})
        pts, score = decode_simcc(
            np.asarray(simcc_x)[0],
            np.asarray(simcc_y)[0],
            self.simcc_split,
            self.input_size,
            center,
            scale,
        )
        return to_canonical(pts, score, self._mapping)


@dataclass
class RTMOProcessor:
    model_id: str
    path: Path
    providers: list[str]
    schema: str = "coco17"
    input_size: tuple[int, int] = (640, 640)
    precision: str = "fp32"
    session_maker: SessionMaker = field(default=make_session, repr=False)

    def __post_init__(self) -> None:
        self._sess = self.session_maker(self.path, self.providers)
        self._input = self._sess.get_inputs()[0].name
        self._sha = file_sha256(self.path)
        self._mapping: dict[Kp, int] = MAPPINGS[self.schema]

    @property
    def capabilities(self) -> SkeletonCapabilities:
        return frozenset(self._mapping)

    @property
    def session_providers(self) -> tuple[str, ...]:
        return (str(self._sess.get_providers()[0]),)

    @property
    def info(self) -> ProcessorInfo:
        return ProcessorInfo(self.model_id, self._sha, self.session_providers[0], self.precision)

    def reset(self) -> None:
        return None

    def process(self, frame: Frame) -> Pose | None:
        blob, ratio = letterbox(frame.image, self.input_size)
        dets, kpts = run_session(self._sess, {self._input: blob})
        dets, kpts = np.asarray(dets)[0], np.asarray(kpts)[0]
        keep = dets[:, 4] >= DET_SCORE_MIN
        if not keep.any():
            return None
        boxes = dets[keep, :4]
        i = int(np.argmax((boxes[:, 2] - boxes[:, 0]) * (boxes[:, 3] - boxes[:, 1])))
        person = kpts[keep][i]
        return to_canonical(person[:, :2] / ratio, person[:, 2], self._mapping)
