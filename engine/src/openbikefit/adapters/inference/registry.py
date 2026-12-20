"""Model registry (``models/manifest.json``) and safe installation of the weights.

Weights are never committed. They are downloaded on demand from an allow-list of official hosts,
over HTTPS, checked against the sha256 of the manifest before anything is extracted, and
extracted member by member (no absolute path, no ``..``, only expected file types).
Nothing downloaded is ever executed.
"""

from __future__ import annotations

import hashlib
import json
import logging
import shutil
import urllib.request
import zipfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any
from urllib.parse import urlparse

from openbikefit.domain.errors import DomainError, NotFoundError

log = logging.getLogger(__name__)

ALLOWED_HOSTS = frozenset(
    {"download.openmmlab.com", "huggingface.co", "storage.googleapis.com", "github.com"}
)
# Official CDNs the allowed hosts redirect to.
ALLOWED_REDIRECT_SUFFIXES = (".hf.co", ".githubusercontent.com")
EXTRACT_SUFFIXES = frozenset({".onnx", ".json"})
ZIP_MAGIC = b"PK\x03\x04"
CHUNK = 1 << 20
DOWNLOAD_TIMEOUT_S = 60
USER_AGENT = "openbikefit-engine"

Progress = Callable[[int, int | None], None]


class ModelNotInstalledError(DomainError):
    """The weights of a model are not on disk yet."""


class ModelIntegrityError(DomainError):
    """A downloaded file does not match the manifest, or is unsafe."""


@dataclass(frozen=True, slots=True)
class ModelEntry:
    id: str
    runtime: str  # "rtmpose", "rtmo", "mediapipe", "yolox"
    schema: str | None
    detector: str | None
    input_size: tuple[int, int] | None
    file: str  # path of the weights relative to the models directory
    url: str
    sha256: str  # of the downloaded file (the archive when zipped)
    download_bytes: int
    weights_license: str
    heel_toe: bool
    training_data_caveat: str | None

    @staticmethod
    def from_json(d: dict[str, Any]) -> ModelEntry:
        size = d.get("input_size")
        return ModelEntry(
            id=str(d["id"]),
            runtime=str(d["runtime"]),
            schema=d.get("schema"),
            detector=d.get("detector"),
            input_size=(int(size[0]), int(size[1])) if size else None,
            file=str(d["file"]),
            url=str(d["url"]),
            sha256=str(d["sha256"]),
            download_bytes=int(d.get("download_bytes", 0)),
            weights_license=str(d.get("weights_license", "")),
            heel_toe=bool(d.get("heel_toe", False)),
            training_data_caveat=d.get("training_data_caveat"),
        )


def check_url(url: str) -> None:
    parsed = urlparse(url)
    host = parsed.hostname or ""
    allowed = host in ALLOWED_HOSTS or host.endswith(ALLOWED_REDIRECT_SUFFIXES)
    if parsed.scheme != "https" or not allowed:
        raise ModelIntegrityError(f"refused URL (not https or host not allowed): {url}")


def safe_extract(archive: Path, target: Path) -> list[Path]:
    extracted: list[Path] = []
    with zipfile.ZipFile(archive) as zf:
        for member in zf.infolist():
            name = PurePosixPath(member.filename)
            if member.is_dir():
                continue
            if name.is_absolute() or ".." in name.parts or ":" in member.filename:
                raise ModelIntegrityError(f"unsafe path in archive: {member.filename}")
            if name.suffix.lower() not in EXTRACT_SUFFIXES:
                continue
            out = target.joinpath(*name.parts)
            out.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(member) as src, out.open("wb") as dst:
                shutil.copyfileobj(src, dst, CHUNK)
            extracted.append(out)
    return extracted


def _urlopen(request: urllib.request.Request) -> Any:
    return urllib.request.urlopen(request, timeout=DOWNLOAD_TIMEOUT_S)


class ModelRegistry:
    def __init__(self, manifest: Path, models_dir: Path) -> None:
        data = json.loads(manifest.read_text(encoding="utf-8"))
        self._entries = {m["id"]: ModelEntry.from_json(m) for m in data["models"]}
        self._dir = models_dir

    @property
    def directory(self) -> Path:
        return self._dir

    def entries(self) -> list[ModelEntry]:
        return list(self._entries.values())

    def entry(self, model_id: str) -> ModelEntry:
        try:
            return self._entries[model_id]
        except KeyError:
            raise NotFoundError(f"unknown model {model_id!r}") from None

    def weights_path(self, model_id: str) -> Path:
        return self._dir / self.entry(model_id).file

    def is_installed(self, model_id: str) -> bool:
        return self.weights_path(model_id).is_file()

    def require(self, model_id: str) -> Path:
        path = self.weights_path(model_id)
        if not path.is_file():
            raise ModelNotInstalledError(f"model {model_id!r} is not installed")
        return path

    def install(
        self,
        model_id: str,
        progress: Progress | None = None,
        opener: Callable[[urllib.request.Request], Any] | None = None,
    ) -> Path:
        """Download, verify and extract ``model_id`` (and its detector). Idempotent."""
        entry = self.entry(model_id)
        if entry.detector:
            self.install(entry.detector, progress, opener)
        if self.is_installed(model_id):
            return self.weights_path(model_id)
        downloads = self._dir / "downloads"
        downloads.mkdir(parents=True, exist_ok=True)
        name = PurePosixPath(urlparse(entry.url).path).name
        archive = downloads / name
        self._download(entry, archive, progress, opener)
        if name.endswith(".zip"):
            with archive.open("rb") as f:
                if f.read(4) != ZIP_MAGIC:
                    raise ModelIntegrityError(f"{name} is not a zip archive")
            safe_extract(archive, self._dir / PurePosixPath(entry.file).parts[0])
            archive.unlink()
        else:
            target = self.weights_path(model_id)
            target.parent.mkdir(parents=True, exist_ok=True)
            archive.replace(target)
        path = self.require(model_id)
        log.info("installed model %s", model_id)
        return path

    def _download(
        self,
        entry: ModelEntry,
        dest: Path,
        progress: Progress | None,
        opener: Callable[[urllib.request.Request], Any] | None,
    ) -> None:
        check_url(entry.url)
        tmp = dest.with_suffix(dest.suffix + ".part")
        digest = hashlib.sha256()
        done = 0
        request = urllib.request.Request(entry.url, headers={"User-Agent": USER_AGENT})
        open_url = opener or _urlopen
        with open_url(request) as resp:
            check_url(resp.geturl())
            with tmp.open("wb") as f:
                while chunk := resp.read(CHUNK):
                    digest.update(chunk)
                    done += len(chunk)
                    f.write(chunk)
                    if progress:
                        progress(done, entry.download_bytes or None)
        if digest.hexdigest() != entry.sha256:
            tmp.unlink(missing_ok=True)
            raise ModelIntegrityError(f"sha256 mismatch for {entry.id}")
        tmp.replace(dest)
