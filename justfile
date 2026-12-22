# Common tasks (ARCHITECTURE.md §4). Install just: https://just.systems
# On Windows, just runs recipes with PowerShell.

set windows-shell := ["powershell.exe", "-NoLogo", "-NoProfile", "-Command"]

default:
    @just --list

# Install every dependency (Python workspace, Node workspace)
setup:
    uv sync --all-packages
    pnpm install

# Engine in simulated mode + desktop UI dev server (two terminals: see README)
engine:
    uv run python -m openbikefit.engine --simulated --allow-origin http://localhost:1420

ui:
    pnpm --filter @openbikefit/desktop dev

# Tauri shell pointing at a dev engine
desktop:
    pnpm --filter @openbikefit/desktop tauri dev

# Lint and format checks
lint:
    uv run ruff check .
    uv run ruff format --check .
    uv run lint-imports
    pnpm -r lint
    pnpm --filter @openbikefit/desktop arch

fmt:
    uv run ruff check --fix .
    uv run ruff format .
    pnpm -r format

# Static types
typecheck:
    uv run pyright
    pnpm -r typecheck

# Tests
test:
    uv run pytest engine bench
    pnpm -r test

# Everything CI runs, locally
check: lint typecheck test contracts-check

# Regenerate the API contracts from the pydantic schemas, then the TypeScript types
gen-contracts:
    uv run python -m openbikefit.contracts contracts
    pnpm --filter @openbikefit/desktop gen:api

contracts-check:
    uv run python -m openbikefit.contracts contracts
    git diff --exit-code -- contracts

# Regenerate the desktop UI test fixtures from the engine (simulated mode)
ui-fixtures:
    uv run python scripts/make_ui_fixtures.py

# Interface preview without Node: serve the CI's "desktop-preview" artifact from <dir> and run a
# simulated engine it can reach (port and secret are fixed by that preview build).
ui-preview dir:
    OBF_SESSION_SECRET=preview-only uv run python -m openbikefit.engine --simulated --port 47800 --allow-origin http://127.0.0.1:4173 & python -m http.server 4173 --bind 127.0.0.1 --directory {{dir}}

# Pose-model benchmark (spike S7); see bench/README.md
bench model="rtmpose-m-halpe26":
    uv run python -m openbikefit_bench.zenodo --model {{model}} --perturb
