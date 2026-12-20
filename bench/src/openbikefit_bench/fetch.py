"""Download benchmark assets from an allow-list of official hosts, with integrity checks.

- HTTPS only, hosts restricted to ALLOWED_HOSTS.
- File type checked from its first bytes, not its name.
- Archives are extracted member by member, refusing absolute paths and '..'.
- Nothing downloaded is ever executed. Each download is logged with its sha256 in
  bench/datasets/downloads.json, so a later run can verify the files are unchanged.
"""

from __future__ import annotations

import hashlib
import json
import logging
import sys
import urllib.request
import zipfile
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from urllib.parse import urlparse

log = logging.getLogger("obf-fetch")

ROOT = Path(__file__).resolve().parents[3]
DATA = ROOT / "bench" / "data"
LEDGER = ROOT / "bench" / "datasets" / "downloads.json"
MANIFEST = ROOT / "models" / "manifest.json"

ALLOWED_HOSTS = frozenset(
    {
        "download.openmmlab.com",
        "huggingface.co",
        "storage.googleapis.com",
        "zenodo.org",
    }
)
# Official CDNs that the allowed hosts redirect to (Hugging Face serves files from *.hf.co).
ALLOWED_REDIRECT_SUFFIXES = (".hf.co",)
MAGIC = {b"PK\x03\x04": "zip"}
EXTRACT_SUFFIXES = frozenset({".onnx", ".json", ".xml", ".jpg", ".jpeg", ".png", ".md", ".txt"})
CHUNK = 1 << 20
USER_AGENT = "openbikefit-bench/0.0.1"

ZENODO_FILES = {
    "annotations.xml": "https://zenodo.org/records/20800829/files/annotations.xml?download=1",
    "images.zip": "https://zenodo.org/records/20800829/files/images.zip?download=1",
    "README.md": "https://zenodo.org/records/20800829/files/README.md?download=1",
}


def check_url(url: str) -> None:
    parsed = urlparse(url)
    host = parsed.hostname or ""
    allowed = host in ALLOWED_HOSTS or host.endswith(ALLOWED_REDIRECT_SUFFIXES)
    if parsed.scheme != "https" or not allowed:
        raise ValueError(f"refused URL (not https or host not allowed): {url}")


def download(url: str, dest: Path) -> tuple[str, int]:
    check_url(url)
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    h = hashlib.sha256()
    size = 0
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=60) as resp:
        final = resp.geturl()
        check_url(final)
        with tmp.open("wb") as f:
            while chunk := resp.read(CHUNK):
                h.update(chunk)
                size += len(chunk)
                f.write(chunk)
    tmp.replace(dest)
    log.info("downloaded %s (%.1f MB)", dest.name, size / 2**20)
    return h.hexdigest(), size


def file_type(path: Path) -> str:
    with path.open("rb") as f:
        head = f.read(4)
    return MAGIC.get(head, "other")


def safe_extract(archive: Path, target: Path) -> list[str]:
    extracted: list[str] = []
    with zipfile.ZipFile(archive) as zf:
        for member in zf.infolist():
            name = PurePosixPath(member.filename)
            if member.is_dir():
                continue
            if name.is_absolute() or ".." in name.parts:
                raise ValueError(f"unsafe path in archive: {member.filename}")
            if name.suffix.lower() not in EXTRACT_SUFFIXES:
                log.info("skipped %s", member.filename)
                continue
            out = target / Path(*name.parts)
            out.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(member) as src, out.open("wb") as dst:
                while chunk := src.read(CHUNK):
                    dst.write(chunk)
            extracted.append(str(out.relative_to(DATA)))
    return extracted


def record(entry: dict[str, object]) -> None:
    ledger = json.loads(LEDGER.read_text(encoding="utf-8")) if LEDGER.exists() else []
    ledger = [e for e in ledger if e.get("url") != entry["url"]]
    ledger.append(entry)
    LEDGER.write_text(json.dumps(ledger, indent=2), encoding="utf-8")


def already_fetched(url: str) -> bool:
    if not LEDGER.exists():
        return False
    for entry in json.loads(LEDGER.read_text(encoding="utf-8")):
        if entry.get("url") == url and (DATA / str(entry["file"])).exists():
            log.info("already downloaded: %s", entry["file"])
            return True
    return False


def fetch_one(url: str, dest: Path, extract_to: Path | None) -> None:
    if already_fetched(url):
        return
    digest, size = download(url, dest)
    kind = file_type(dest)
    members: list[str] = []
    if extract_to is not None:
        if kind != "zip":
            raise ValueError(f"{dest.name} is not a zip archive")
        members = safe_extract(dest, extract_to)
    record(
        {
            "url": url,
            "file": str(dest.relative_to(DATA)),
            "sha256": digest,
            "bytes": size,
            "type": kind,
            "extracted": members,
            "downloaded": datetime.now(UTC).isoformat(timespec="seconds"),
        }
    )


def fetch_models() -> None:
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    for model in manifest["models"]:
        url: str = model["url"]
        folder = DATA / "models" / Path(model["file"]).parts[0]
        name = PurePosixPath(urlparse(url).path).name
        if name.endswith(".zip"):
            fetch_one(url, DATA / "downloads" / name, folder)
        else:
            fetch_one(url, DATA / "models" / model["file"], None)


def fetch_zenodo() -> None:
    folder = DATA / "zenodo-cycling-pose"
    for name, url in ZENODO_FILES.items():
        extract = folder / "images" if name.endswith(".zip") else None
        fetch_one(url, folder / name, extract)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    targets = sys.argv[1:] or ["models"]
    for target in targets:
        {"models": fetch_models, "zenodo": fetch_zenodo}[target]()


if __name__ == "__main__":
    main()
