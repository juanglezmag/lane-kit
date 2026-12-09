#!/usr/bin/env bash
# stack.sh — el unico acceso al stack docker de cada worktree (`lane stack <args>`).
#
# Cada worktree con slot levanta su propio proyecto compose (<proyecto>-s<N>) con puertos propios
# y logs fuera del worktree. Sin slot, el worktree principal usa el stack compartido; un carril sin
# slot no puede levantar nada (pisaria al resto).
#
# Configuracion en .lane/lane.ini, seccion [stack]. Tu compose debe leer los puertos de entorno:
#   ports: ["${LANE_PORT_BACKEND:-8000}:8000"]
#
# Uso:
#   lane stack assign                 asigna un slot libre (idempotente)
#   lane stack release                libera el slot; exige el stack parado
#   lane stack info                   slot, proyecto, puertos y logs
#   lane stack wait [--timeout s]     espera a las URLs de [stack] wait y avisa si la imagen es vieja
#   lane stack fresh                  falla si alguna imagen es mas vieja que el codigo de build_paths
#   lane stack <args de compose>      up | ps | logs --tail=200 api | exec ... (up va siempre con -d)
set -euo pipefail

root="$(git rev-parse --show-toplevel)"
common="$(git rev-parse --path-format=absolute --git-common-dir)"
main="$(git worktree list --porcelain | sed -n '1s/^worktree //p')"
core="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")" && pwd)"
cfg() { python3 "$core/lanecfg.py" get "$1" "${2:-}"; }
# flock(1) no existe en macOS. Python toma el mismo flock(2) sobre el fd heredado: el bloqueo es de la
# descripcion abierta (compartida con este shell), asi que sigue puesto al salir python y se suelta igual.
lock_fd9() { python3 -c 'import fcntl; fcntl.flock(9, fcntl.LOCK_EX)'; }
unlock_fd9() { python3 -c 'import fcntl; fcntl.flock(9, fcntl.LOCK_UN)'; }
slot_file="$root/.lane/slot.env"
registry="$common/lane-slots"
project_name="$(cfg project.name "$(basename "$main")")"
max_slots="$(cfg stack.max_slots 20)"
read -r -a compose_files <<<"$(cfg stack.compose_files docker-compose.yml | tr ',' ' ')"

ensure_excluded() {
  local ex="$common/info/exclude"
  grep -qxF '/.lane/slot.env' "$ex" 2>/dev/null || echo '/.lane/slot.env' >>"$ex"
}

port_map() { # imprime NOMBRE=PUERTO por linea para la clave dada
  cfg "$1" | tr ',' '\n' | sed 's/^ *//;s/ *$//' | grep '=' || true
}

assign() {
  ensure_excluded
  mkdir -p "$root/.lane"
  if [[ ! -f "$slot_file" ]]; then
    exec 9>"${registry}.lock"
    lock_fd9
    touch "$registry"
    local live n
    live="$(mktemp)"
    while read -r n path; do [[ -d "$path" ]] && echo "$n $path"; done <"$registry" >"$live"
    mv "$live" "$registry"
    for ((n = 1; n <= max_slots; n++)); do grep -q "^${n} " "$registry" || break; done
    if ((n > max_slots)); then
      echo "error: no quedan slots libres (maximo ${max_slots}). Libera uno: lane done <slug> o lane stack release" >&2
      exit 1
    fi
    echo "${n} ${root}" >>"$registry"
    {
      echo "LANE_SLOT=${n}"
      echo "COMPOSE_PROJECT_NAME=${project_name}-s${n}"
      while IFS='=' read -r name base; do
        echo "LANE_PORT_${name}=$((base + n))"
      done < <(port_map stack.slot_ports)
      echo "LANE_LOG_DIR=${HOME}/.lane-logs/$(basename "$root")"
    } >"$slot_file"
    unlock_fd9
  fi
  link_from_main
  info
}

link_from_main() {
  # Ficheros que no estan en git (.env, datos de demo): se enlazan a los del worktree principal.
  # Si faltan, docker crea el bind mount como root dentro del worktree y luego no se puede borrar.
  local f
  for f in $(cfg stack.link_from_main | tr ',' ' '); do
    [[ -e "$root/$f" || "$root" == "$main" ]] && continue
    if [[ -e "$main/$f" ]]; then
      ln -s "$main/$f" "$root/$f"
      echo "  enlace:   $f -> $main/$f"
    else
      echo "  aviso:    no hay $f en $main; crealo antes de 'lane stack up'" >&2
    fi
  done
}

release() {
  [[ -f "$slot_file" ]] || { echo "sin slot: nada que liberar"; return; }
  local project
  project="$(sed -n 's/^COMPOSE_PROJECT_NAME=//p' "$slot_file")"
  if [[ -n "$(docker ps -q --filter "label=com.docker.compose.project=${project}" 2>/dev/null)" ]]; then
    echo "ABORTADO: el stack ${project} sigue arriba. El operador lo baja con: lane stack off $(basename "$root")" >&2
    exit 1
  fi
  exec 9>"${registry}.lock"
  lock_fd9
  local rest
  rest="$(mktemp)"
  grep -vF " ${root}" "$registry" >"$rest" || true
  mv "$rest" "$registry"
  rm -f "$slot_file"
  echo "slot liberado (${project})"
}

ports_now() { # NOMBRE=PUERTO efectivos de este worktree
  if [[ -f "$slot_file" ]]; then
    sed -n 's/^LANE_PORT_\([A-Za-z0-9_]*\)=\(.*\)$/\1=\2/p' "$slot_file"
  else
    port_map stack.shared_ports
  fi
}

info() {
  if [[ -f "$slot_file" ]]; then
    echo "  slot:     $(sed -n 's/^LANE_SLOT=//p' "$slot_file") (proyecto $(sed -n 's/^COMPOSE_PROJECT_NAME=//p' "$slot_file"))"
    echo "  logs:     $(sed -n 's/^LANE_LOG_DIR=//p' "$slot_file")"
  else
    echo "  sin slot: stack compartido (proyecto ${project_name})"
  fi
  ports_now | sed 's/^/  puerto:   /'
}

prepare_compose() {
  cd "$root"
  local files=() f
  for f in "${compose_files[@]}"; do files+=(-f "$f"); done
  if [[ ! -f "$slot_file" ]]; then
    cmd=(docker compose -p "$project_name" "${files[@]}")
    return
  fi
  set -a
  # shellcheck disable=SC1090
  source "$slot_file"
  # shellcheck disable=SC2034 # exportadas por set -a para el compose (user: "${LANE_UID}:${LANE_GID}")
  LANE_UID="$(id -u)"
  # shellcheck disable=SC2034
  LANE_GID="$(id -g)"
  set +a
  mkdir -p "$LANE_LOG_DIR"
  link_from_main >/dev/null
  cmd=(docker compose -p "$COMPOSE_PROJECT_NAME" "${files[@]}")
}

# Evidencia de runtime contra una imagen vieja. Compara la fecha de
# cada imagen del proyecto con el ultimo cambio (commit o fichero sin commitear) en build_paths.
fresh() {
  prepare_compose
  local paths code_ts newest_dirty stale=0 svc img_ts
  read -r -a paths <<<"$(cfg stack.build_paths | tr ',' ' ')"
  ((${#paths[@]})) || { echo "fresh: sin [stack] build_paths; no se comprueba"; return 0; }
  code_ts="$(git -C "$root" log -1 --format=%ct -- "${paths[@]}" 2>/dev/null || echo 0)"
  # Portable (macOS/Linux): sin `stat -c` ni `date -d`, que son solo de GNU.
  newest_dirty="$(git -C "$root" status --porcelain -- "${paths[@]}" | awk '{print $NF}' |
    python3 -c 'import os, sys; r = sys.argv[1]; ps = [os.path.join(r, p) for p in sys.stdin.read().split()]; print(max([int(os.path.getmtime(p)) for p in ps if os.path.exists(p)] or [0]))' "$root")"
  [[ -n "$newest_dirty" && "$newest_dirty" -gt "${code_ts:-0}" ]] && code_ts="$newest_dirty"
  # Una linea `<svc> <epoch>` por servicio construido (ver image_ts.py: containerd, sin date -d, sin imagenes descargadas).
  while read -r svc img_ts; do
    [[ -z "$svc" ]] && continue
    if [[ -n "$img_ts" && "$img_ts" -lt "${code_ts:-0}" ]]; then
      echo "VIEJA: la imagen de '$svc' es anterior al ultimo cambio en ${paths[*]}" >&2
      stale=1
    fi
  done < <("${cmd[@]}" config --format json 2>/dev/null | python3 "$core/image_ts.py" || true)
  if ((stale)); then
    echo "help: lane stack up -d --build   (sin esto, la evidencia de runtime es del codigo viejo)" >&2
    return 1
  fi
  echo "fresh: las imagenes son posteriores al codigo de ${paths[*]}"
}

wait_ready() {
  local timeout=600 interval="${STACK_WAIT_INTERVAL:-5}"
  while (($#)); do
    case "$1" in
      --timeout) timeout="${2:?--timeout necesita segundos}"; shift 2 ;;
      *) echo "uso: lane stack wait [--timeout <segundos>]" >&2; exit 2 ;;
    esac
  done
  local spec checks=() deadline=$((SECONDS + timeout)) all line url codes got name port
  spec="$(cfg stack.wait)"
  [[ -n "$spec" ]] || { echo "error: falta [stack] wait en .lane/lane.ini (url codigos ; url codigos)" >&2; exit 2; }
  while IFS='=' read -r name port; do spec="${spec//\{$name\}/$port}"; done < <(ports_now)
  IFS=';' read -r -a checks <<<"$spec"
  prepare_compose
  while :; do
    all=1 line=""
    for c in "${checks[@]}"; do
      read -r url codes <<<"$c"
      got="$(curl -s -o /dev/null -m 3 -w '%{http_code}' "$url" || true)"
      line+=" ${url}=${got:-000}"
      [[ ",${codes}," == *",${got},"* ]] || all=0
    done
    if ((all)); then
      echo "listo:${line}"
      fresh || true
      return 0
    fi
    ((SECONDS >= deadline)) && break
    echo "esperando (quedan $((deadline - SECONDS))s):${line}"
    sleep "$interval"
  done
  echo "TIMEOUT tras ${timeout}s:${line}" >&2
  echo "Servicios (incluidos los caidos):" >&2
  "${cmd[@]}" ps -a >&2 || true
  exit 1
}

compose() {
  if [[ ! -f "$slot_file" && "$root" != "$main" ]]; then
    case "${1:-}" in
      up | start | create | run)
        echo "sin slot: este carril no tiene stack propio. Pide uno: lane stack assign && lane stack $*" >&2
        exit 1
        ;;
    esac
  fi
  local -a args=("$@")
  case "${1:-}" in
    up)
      # Un `up` en primer plano adjunta los logs; el timeout de la herramienta lo mata y para el stack.
      if ! printf '%s\n' "$@" | grep -qxE -- '-d|--detach|--wait|--attach|--abort-on-container-exit'; then
        args=(up -d "${@:2}")
        echo "stack.sh: 'up' corre en segundo plano. Espera con: lane stack wait" >&2
      fi
      ;;
    ps) [[ $# -eq 1 ]] && args=(ps -a) ;; # sin -a no se ven los servicios caidos
  esac
  prepare_compose
  exec "${cmd[@]}" "${args[@]}"
}

case "${1:-}" in
  "" | -h | --help) sed -n '2,/^set -euo pipefail$/{/^set -euo pipefail$/!p}' "$0"; exit 2 ;;
  assign) assign ;;
  release) release ;;
  info) info ;;
  fresh) fresh ;;
  wait) shift; wait_ready "$@" ;;
  *) compose "$@" ;;
esac
