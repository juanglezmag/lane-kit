#!/usr/bin/env bash
# lane:tags=backend,fast
# lane:recipe Capas que solo importan hacia dentro (Python). Configura [arch] en .lane/lane.ini.
# Repo legacy: `lane arch --init-baseline` una vez; luego solo rompen las violaciones nuevas.
set -euo pipefail
python3 "$LANE_CORE/arch_check.py"
