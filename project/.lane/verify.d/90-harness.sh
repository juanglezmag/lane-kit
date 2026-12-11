#!/usr/bin/env bash
# lane:tags=harness,fast
# Una sola fuente de instrucciones y ningun agente del repo con shell sin guard.
set -euo pipefail
python3 "$LANE_CORE/check_harness.py"
