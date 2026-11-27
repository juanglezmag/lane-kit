#!/usr/bin/env bash
# lane:tags=frontend
# lane:recipe Node: los scripts lint/typecheck/test/build que existan en package.json (LANE_NODE_DIR, por defecto .)
set -euo pipefail
dir="${LANE_NODE_DIR:-.}"
[[ -f "$dir/package.json" ]] || { echo "node: no hay $dir/package.json" >&2; exit 1; }
for s in lint typecheck test build; do
  if node -e "process.exit(require('./$dir/package.json').scripts?.['$s'] ? 0 : 1)" 2>/dev/null; then
    echo "--- npm run $s"
    CI=1 npm --prefix "$dir" run "$s"
  fi
done
