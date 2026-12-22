"""Bundle the Python engine for the desktop installer (issue #29, ARCHITECTURE.md §13, D7).

Builds ``<out>/python``: a standalone CPython (python-build-standalone, through uv) with the
engine and its locked dependencies installed, plus the model manifest and the fitting
literature next to it (the engine finds them by walking up from its package).

On Windows the ONNX Runtime build is ``onnxruntime-directml``: it runs on any DirectX 12 GPU
(NVIDIA, AMD, Intel) and on the CPU without one, so the installed app needs no setup.

    uv run --no-project python apps/desktop/scripts/bundle_engine.py --out <dir>

Standard library only: it runs before anything is installed.
"""

from __future__ import annotations

import argparse
import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
PYTHON_VERSION = "3.12"
# DirectML builds of ONNX Runtime stop at 1.24 (DirectML is in maintenance, §18).
DIRECTML_RUNTIME = "onnxruntime-directml==1.24.4"
SMOKE = (
    "import onnxruntime as o, openbikefit.bootstrap as b; "
    "print(','.join(o.get_available_providers())); print(b.read_literature()[:1])"
)


def run(*args: str, capture: bool = False) -> str:
    print("+", " ".join(args), flush=True)
    done = subprocess.run(args, check=True, text=True, capture_output=capture, cwd=ROOT)
    return done.stdout if capture else ""


def uv() -> str:
    found = os.environ.get("UV") or shutil.which("uv")
    if not found:
        sys.exit("uv not found: install it or set UV")
    return found


def standalone_python(out: Path) -> Path:
    """Copy a uv-managed (relocatable) CPython into ``out``; return its interpreter."""
    run(uv(), "python", "install", PYTHON_VERSION)
    # --no-project --system: the standalone interpreter, never the workspace's virtualenv.
    found = Path(
        run(
            uv(),
            "python",
            "find",
            "--managed-python",
            "--no-project",
            "--system",
            PYTHON_VERSION,
            capture=True,
        ).strip()
    )
    home = found.parent if platform.system() == "Windows" else found.parent.parent
    if out.exists():
        shutil.rmtree(out)
    shutil.copytree(home, out, symlinks=True)
    if platform.system() == "Windows":
        return out / "python.exe"
    return out / "bin" / "python3"


def requirements(accelerator: str, dest: Path) -> Path:
    """The engine's locked dependencies, with the ONNX Runtime build for ``accelerator``."""
    text = run(
        uv(),
        "export",
        "--frozen",
        "--package",
        "openbikefit",
        "--no-dev",
        "--no-hashes",
        "--no-emit-project",
        "--no-emit-workspace",
        capture=True,
    )
    lines = [line for line in text.splitlines() if line and not line.startswith("#")]
    if accelerator == "directml":
        lines = [line for line in lines if not line.startswith("onnxruntime==")]
        lines.append(DIRECTML_RUNTIME)
    path = dest / "requirements.txt"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def install(python: Path, reqs: Path) -> None:
    common = ["--python", str(python), "--break-system-packages", "--no-cache"]
    run(uv(), "pip", "install", *common, "-r", str(reqs))
    run(uv(), "pip", "install", *common, "--no-deps", str(ROOT / "engine"))


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True, help="becomes <out>/python, ...")
    parser.add_argument(
        "--accelerator",
        choices=["directml", "cpu"],
        default="directml" if platform.system() == "Windows" else "cpu",
    )
    args = parser.parse_args()
    out: Path = args.out.resolve()
    out.mkdir(parents=True, exist_ok=True)

    python = standalone_python(out / "python")
    install(python, requirements(args.accelerator, out))
    (out / "requirements.txt").unlink()
    (out / "models").mkdir(exist_ok=True)
    shutil.copy2(ROOT / "models" / "manifest.json", out / "models" / "manifest.json")
    (out / "docs").mkdir(exist_ok=True)
    shutil.copy2(ROOT / "docs" / "BIKEFITTING.md", out / "docs" / "BIKEFITTING.md")

    providers = run(str(python), "-I", "-c", SMOKE, capture=True).splitlines()[0]
    print("bundled engine providers:", providers)
    if args.accelerator == "directml" and "DmlExecutionProvider" not in providers:
        sys.exit("DirectML is missing from the bundled engine")


if __name__ == "__main__":
    main()
