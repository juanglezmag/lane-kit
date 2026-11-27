#!/usr/bin/env bash
# lane:tags=runtime,slow
# lane:recipe Runtime: el stack del carril levantado desde ESTE commit responde y no deja errores en logs.
# Sin stack propio sale con 3 (OMITIDO): no rompe verify, pero `lane ready` no lo acepta si el
# cambio toca [verify] runtime_paths. Sustituye el smoke por tu comprobacion real cuando la tengas.
set -euo pipefail
if [[ ! -f .lane/slot.env ]]; then
  echo "runtime OMITIDO: el carril no tiene stack propio (el operador: lane stack on <slug>)"
  exit 3
fi
"$LANE_CORE/stack.sh" fresh
"$LANE_CORE/stack.sh" wait --timeout "${LANE_WAIT_TIMEOUT:-600}"
# shellcheck disable=SC1091
source .lane/slot.env
for url in ${LANE_SMOKE_URLS:-}; do
  echo "--- smoke $url"
  curl -fsS -o /dev/null -w '%{http_code}\n' "$url"
done
if "$LANE_CORE/stack.sh" logs --since=15m 2>&1 | grep -E "Traceback|ERROR|panic:"; then
  echo "ROJO: errores en los logs del stack en los ultimos 15 min" >&2
  exit 1
fi
