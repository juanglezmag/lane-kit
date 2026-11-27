#!/usr/bin/env bash
# lane:tags=backend
# lane:recipe Python: pytest con gate de cobertura (LANE_COV_MIN, por defecto 80)
set -euo pipefail
run() { if [[ -f uv.lock ]]; then uv run "$@"; elif [[ -f poetry.lock ]]; then poetry run "$@"; else "$@"; fi; }
run pytest -q --tb=short --cov --cov-fail-under="${LANE_COV_MIN:-80}"
