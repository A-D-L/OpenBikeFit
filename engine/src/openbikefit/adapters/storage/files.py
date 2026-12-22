# pyright: reportUnknownVariableType=false, reportUnknownArgumentType=false, reportUnknownMemberType=false
# (onnxruntime, cv2 and pyarrow ship no complete type information: untyped values stop here)
"""File stores: immutable keypoint tracks in Parquet, videos addressed by their sha256."""

from __future__ import annotations

import hashlib
import shutil
import uuid
from pathlib import Path

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

from openbikefit.domain.entities import Video
from openbikefit.domain.errors import ConflictError, NotFoundError
from openbikefit.domain.kinematics import Track
from openbikefit.domain.skeleton import NUM_KEYPOINTS, Kp

TRACK_FORMAT_VERSION = "1"
CHUNK = 1 << 20


def _columns() -> list[str]:
    cols = ["ts"]
    for kp in Kp:
        name = kp.name.lower()
        cols += [f"{name}_x", f"{name}_y", f"{name}_conf"]
    return cols


class ParquetTrackStore:
    """Implements :class:`~openbikefit.application.ports.TrackStore`."""

    def __init__(self, directory: Path) -> None:
        self._dir = directory
        directory.mkdir(parents=True, exist_ok=True)

    def _path(self, track_id: str) -> Path:
        if not track_id or any(c in track_id for c in "/\\.:"):
            raise NotFoundError(f"invalid track id {track_id!r}")
        return self._dir / f"{track_id}.parquet"

    def write(self, track_id: str, track: Track, metadata: dict[str, str]) -> None:
        path = self._path(track_id)
        if path.exists():
            raise ConflictError(f"track {track_id} already exists and is immutable")
        arrays: list[pa.Array] = [pa.array(track.ts, type=pa.float64())]
        for kp in Kp:
            arrays.append(pa.array(track.xy[:, kp, 0], type=pa.float32()))
            arrays.append(pa.array(track.xy[:, kp, 1], type=pa.float32()))
            arrays.append(pa.array(track.conf[:, kp], type=pa.float32()))
        meta = {**metadata, "format_version": TRACK_FORMAT_VERSION}
        table = pa.Table.from_arrays(arrays, names=_columns()).replace_schema_metadata(meta)
        tmp = path.with_suffix(".tmp")
        pq.write_table(table, tmp, compression="zstd")
        tmp.replace(path)

    def read(self, track_id: str) -> Track:
        path = self._path(track_id)
        if not path.exists():
            raise NotFoundError(f"track {track_id} not found")
        table = pq.read_table(path)
        n = table.num_rows
        xy = np.empty((n, NUM_KEYPOINTS, 2))
        conf = np.empty((n, NUM_KEYPOINTS))
        for kp in Kp:
            name = kp.name.lower()
            xy[:, kp, 0] = table.column(f"{name}_x").to_numpy()
            xy[:, kp, 1] = table.column(f"{name}_y").to_numpy()
            conf[:, kp] = table.column(f"{name}_conf").to_numpy()
        return Track(ts=table.column("ts").to_numpy().astype(np.float64), xy=xy, conf=conf)

    def metadata(self, track_id: str) -> dict[str, str]:
        raw = pq.read_schema(self._path(track_id)).metadata or {}
        return {k.decode(): v.decode() for k, v in raw.items()}

    def delete(self, track_id: str) -> None:
        self._path(track_id).unlink(missing_ok=True)


def file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(CHUNK):
            h.update(chunk)
    return h.hexdigest()


class FileVideoStore:
    """Implements :class:`~openbikefit.application.ports.VideoStore`.

    Files are named by content hash: importing the same video twice stores it once.
    """

    def __init__(self, directory: Path) -> None:
        self._dir = directory
        directory.mkdir(parents=True, exist_ok=True)

    def import_file(self, source: Path) -> Video:
        if not source.is_file():
            raise NotFoundError(f"video {source.name} not found")
        digest = file_sha256(source)
        suffix = source.suffix.lower() or ".mp4"
        target = self._dir / f"{digest}{suffix}"
        if not target.exists():
            tmp = self._dir / f"{uuid.uuid4().hex}.part"
            shutil.copyfile(source, tmp)
            tmp.replace(target)
        return Video(
            id=digest[:32], sha256=digest, filename=target.name, size_bytes=target.stat().st_size
        )

    def path(self, video: Video) -> Path:
        return self._dir / video.filename

    def delete(self, video: Video) -> None:
        self.path(video).unlink(missing_ok=True)

    def used_bytes(self) -> int:
        return sum(p.stat().st_size for p in self._dir.iterdir() if p.is_file())
