#!/usr/bin/env bash
# lane:tags=harness,fast
# Una sola fuente de instrucciones, ningun agente del repo con shell sin guard, y el ledger no
# marca "aplicado" sin un control que exista.
set -euo pipefail
python3 "$LANE_CORE/check_harness.py"
python3 "$LANE_CORE/check_ledger.py"
