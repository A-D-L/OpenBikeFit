"""Export the API contracts generated from the pydantic schemas (``just gen-contracts``).

- ``contracts/openapi.json``: REST, consumed by openapi-typescript in apps/desktop.
- ``contracts/events.schema.json``: WebSocket event union.
- ``contracts/preview.schema.json``: header of the binary preview messages.

CI regenerates them and fails if the committed files differ.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

from pydantic import TypeAdapter

from openbikefit.adapters.api.app import create_app
from openbikefit.adapters.api.schemas import EventMessage, PreviewHeader
from openbikefit.bootstrap import Config, build_services


def _dump(data: Any) -> str:
    return json.dumps(data, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def generate(out: Path, scratch: Path) -> list[Path]:
    config = Config(data_dir=scratch, models_dir=scratch / "models", manifest=scratch / "none.json",
                    simulated=True)
    app = create_app(build_services(config, "contracts"))
    files = {
        out / "openapi.json": app.openapi(),
        out / "events.schema.json": TypeAdapter(EventMessage).json_schema(),
        out / "preview.schema.json": PreviewHeader.model_json_schema(),
    }
    out.mkdir(parents=True, exist_ok=True)
    for path, data in files.items():
        path.write_text(_dump(data), encoding="utf-8", newline="\n")
    return list(files)


def main() -> None:
    import tempfile  # noqa: PLC0415

    out = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("contracts")
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        for path in generate(out, Path(tmp)):
            print(path)  # noqa: T201 (CLI output)


if __name__ == "__main__":
    main()
