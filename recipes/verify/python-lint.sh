#!/usr/bin/env bash
# lane:tags=backend,fast
# lane:recipe Python: ruff check + format --check (detecta poetry o uv)
set -euo pipefail
run() { if [[ -f uv.lock ]]; then uv run "$@"; elif [[ -f poetry.lock ]]; then poetry run "$@"; else "$@"; fi; }
run ruff check .
run ruff format --check .
