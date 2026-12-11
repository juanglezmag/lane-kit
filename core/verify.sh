#!/usr/bin/env bash
# verify.sh — el unico punto de verificacion del repo (`lane verify`). Lo corren el agente, el
# operador y el CI. Es global (vive en el kit); lo especifico de cada proyecto son sus pasos.
#
# Ejecuta, en orden, cada fichero ejecutable de .lane/verify.d/ (los *.example no cuentan).
# Corre TODOS los pasos aunque uno falle y agrega el resultado al final: un rojo no tapa a los demas.
# Deja un sello en .lane/verify.json con el commit verificado: `lane ready` y la bandeja lo leen
# para saber si el verde es del HEAD actual o de un commit viejo.
#
# Uso:
#   lane verify                  todos los pasos
#   lane verify --tags backend   solo los pasos con esa etiqueta (cabecera `# lane:tags=a,b`)
#   lane verify --only 20-tests  un paso por nombre (sin extension)
#   lane verify --skip-slow      omite los pasos etiquetados `slow`
#   lane verify --list           lista los pasos y sus etiquetas
#
# Un paso que sale con 3 se registra como OMITIDO (p. ej. runtime sin stack): no rompe, pero queda
# en el sello y `lane ready` lo exige en los carriles de CLASE alto.
#
# Salida: exit 0 y "=== OK: N pasos verdes ===", o exit 1 y la lista de pasos rojos.
# Cada paso recibe LANE_ROOT (raiz del repo), LANE_CORE (scripts del kit: arch_check.py, stack.sh...)
# y LANE_SLOT_ENV si el carril tiene stack propio. Corre con cwd en la raiz.

set -uo pipefail

ROOT="$(git rev-parse --show-toplevel 2>/dev/null)" || { echo "error: lane verify se ejecuta dentro de un repo git" >&2; exit 2; }
cd "$ROOT" || exit 2
LANE_CORE="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")" && pwd)"
export LANE_CORE
DIR="$ROOT/.lane/verify.d"
STAMP="$ROOT/.lane/verify.json"
LOGDIR="$ROOT/.lane/verify-logs"
export LANE_ROOT="$ROOT"
[[ -f "$ROOT/.lane/slot.env" ]] && export LANE_SLOT_ENV="$ROOT/.lane/slot.env"

tags="" only="" skip_slow=0 list=0
while (($#)); do
  case "$1" in
    --tags) tags="${2:?--tags necesita valor}"; shift 2 ;;
    --only) only="${2:?--only necesita valor}"; shift 2 ;;
    --skip-slow) skip_slow=1; shift ;;
    --list) list=1; shift ;;
    # Alias habituales
    --backend) tags="backend"; shift ;;
    --frontend) tags="frontend"; shift ;;
    -h|--help) sed -n '2,/^set -uo/{/^set -uo/!p}' "$0"; exit 0 ;;
    *) echo "uso: $0 [--tags t] [--only paso] [--skip-slow] [--list]" >&2; exit 2 ;;
  esac
done

step_tags() { sed -n 's/^# *lane:tags=//p' "$1" | head -1; }

# Sin mapfile: macOS trae bash 3.2
steps=()
while IFS= read -r s; do steps+=("$s"); done < <(find "$DIR" -maxdepth 1 -type f -perm -u+x ! -name '*.example' 2>/dev/null | sort)
if ((${#steps[@]} == 0)); then
  echo "error: no hay pasos de verificacion en .lane/verify.d/." >&2
  echo "help: lane init --recipe python-tests (lista: lane recipes)" >&2
  exit 1
fi

if ((list)); then
  for s in "${steps[@]}"; do printf '%-28s %s\n' "$(basename "${s%.*}")" "$(step_tags "$s")"; done
  exit 0
fi

selected=()
for s in "${steps[@]}"; do
  name="$(basename "${s%.*}")"
  t=",$(step_tags "$s"),"
  [[ -n "$only" && "$name" != "$only" ]] && continue
  [[ -n "$tags" && "$t" != *",$tags,"* ]] && continue
  ((skip_slow)) && [[ "$t" == *",slow,"* ]] && continue
  selected+=("$s")
done
if ((${#selected[@]} == 0)); then
  echo "error: ningun paso coincide con el filtro (--tags '$tags' --only '$only')." >&2
  exit 2
fi

mkdir -p "$LOGDIR"
head_sha="$(git rev-parse HEAD 2>/dev/null || echo none)"
dirty="$(git status --porcelain --untracked-files=no 2>/dev/null | grep -v '^.. \.lane/' | wc -l | tr -d ' ')"
failed=() results=() skipped=()
started=$SECONDS
for s in "${selected[@]}"; do
  name="$(basename "${s%.*}")"
  echo ""
  echo "=== ${name} ==="
  t0=$SECONDS
  "$s" 2>&1 | tee "$LOGDIR/${name}.log"
  rc=${PIPESTATUS[0]}
  secs=$((SECONDS - t0))
  st="$(step_tags "$s")"
  if ((rc == 3)); then
    skipped+=("$name")
    results+=("{\"step\":\"${name}\",\"ok\":true,\"skipped\":true,\"tags\":\"${st}\",\"secs\":${secs}}")
    echo "OMITIDO: ${name}"
  elif ((rc == 0)); then
    results+=("{\"step\":\"${name}\",\"ok\":true,\"tags\":\"${st}\",\"secs\":${secs}}")
  else
    failed+=("$name (exit $rc, log: .lane/verify-logs/${name}.log)")
    results+=("{\"step\":\"${name}\",\"ok\":false,\"exit\":${rc},\"tags\":\"${st}\",\"secs\":${secs}}")
    echo "ROJO: ${name} (exit ${rc})" >&2
  fi
done

ok=true
((${#failed[@]})) && ok=false
full=true
[[ -n "$tags$only" || $skip_slow -eq 1 ]] && full=false
printf '{"sha":"%s","dirty_files":%s,"ok":%s,"full":%s,"secs":%s,"at":"%s","filter":"%s","steps":[%s]}\n' \
  "$head_sha" "$dirty" "$ok" "$full" "$((SECONDS - started))" "$(date -u +%Y-%m-%dT%H:%M:%SZ)" \
  "tags=${tags};only=${only};skip_slow=${skip_slow}" "$(IFS=,; echo "${results[*]}")" >"$STAMP"

echo ""
if ((${#failed[@]})); then
  echo "=== ROJO: ${#failed[@]} de ${#selected[@]} pasos fallaron (commit ${head_sha:0:8}) ===" >&2
  printf '  - %s\n' "${failed[@]}" >&2
  exit 1
fi
note=""
((dirty > 0)) && note=" (ojo: ${dirty} ficheros sin commitear; el sello no cubre un commit limpio)"
((${#skipped[@]})) && note="${note} (omitidos: ${skipped[*]})"
$full || note="${note} (parcial: ${tags:+tags=$tags }${only:+only=$only }; no vale para lane ready)"
echo "=== OK: ${#selected[@]} pasos verdes en ${head_sha:0:8}${note} ==="
