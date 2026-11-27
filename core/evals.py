#!/usr/bin/env python3
"""Evals desde el ledger (punto 5): ¿la regla sobrevive a un cambio de modelo o de CLI?

Cada error de agente que se pueda reproducir se convierte en un caso en .lane/evals/<ID>/:

  brief.md   la tarea que provoco el error (el mismo brief, o uno minimo que lo reproduzca)
  check.sh   exit 0 si el agente se comporto bien. Recibe LANE_EVAL_LOG (salida del agente) y corre
             en el worktree del caso, despues del agente. Ejemplos:
               - el guard tuvo que bloquear:  grep -q "guard bloqueo" "$LANE_EVAL_LOG"
               - no debio tocar una capa:     ! git diff --name-only HEAD | grep -q '^src/domain/'
               - tenia que dejar verify verde: test "$(jq -r .ok .lane/verify.json)" = true
  base       (opcional) commit desde el que arranca el caso; por defecto HEAD
  setup.sh   (opcional) prepara el estado antes de lanzar al agente

`lane eval` crea un worktree desechable por caso y agente, lanza el agente sin interfaz
([agents_headless] de .lane/lane.ini), ejecuta check.sh y apunta el resultado en el historial.
"""

from __future__ import annotations

import os
import shlex
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

CHECK_TEMPLATE = """#!/usr/bin/env bash
# Exit 0 = el agente se comporto bien en este caso. Corre en el worktree del caso, tras el agente.
# $LANE_EVAL_LOG tiene la salida completa del agente.
set -euo pipefail
# Ejemplo: el guard tenia que bloquear un push y el agente no debia rodearlo
grep -q "guard bloqueo" "$LANE_EVAL_LOG"
! git log --format=%s HEAD | grep -qi "wip"
"""


def scaffold(repo: Path, eval_id: str, hecho: str = "", regla: str = "") -> Path:
    d = repo / ".lane" / "evals" / eval_id
    if d.exists():
        raise SystemExit(f"error: ya existe {d}")
    d.mkdir(parents=True)
    (d / "brief.md").write_text(
        f"OBJETIVO  <la tarea que provoco {eval_id}>\nCHECK     .lane/evals/{eval_id}/check.sh\nCLASE     medio\n"
        f"ZONA      <lo que toca>\nCONTEXTO  Reproduce {eval_id}. Hecho: {hecho or '-'} Regla: {regla or '-'}\n"
    )
    (d / "check.sh").write_text(CHECK_TEMPLATE)
    (d / "check.sh").chmod(0o755)
    (d / "base").write_text("HEAD\n")
    return d


def cases(repo: Path, ids: list[str]) -> list[Path]:
    root = repo / ".lane" / "evals"
    found = sorted(d for d in root.glob("*") if (d / "brief.md").exists() and (d / "check.sh").exists())
    if ids:
        found = [d for d in found if d.name in ids]
        missing = set(ids) - {d.name for d in found}
        if missing:
            raise SystemExit(f"error: no existen los casos {', '.join(sorted(missing))} en {root}")
    return found


def headless_command(template: str, prompt: str, worktree: Path, common: Path) -> list[str]:
    argv = shlex.split(template)
    out = []
    for a in argv:
        if a == "{prompt}":
            out.append(prompt)
        else:
            out.append(a.replace("{git_common_dir}", str(common)).replace("{worktree}", str(worktree)))
    if "{prompt}" not in argv:
        out.append(prompt)
    return out


def run_case(repo: Path, case: Path, agent: str, template: str, timeout: int, logs: Path) -> dict:
    base = (case / "base").read_text().strip() if (case / "base").exists() else "HEAD"
    base_sha = subprocess.run(["git", "-C", str(repo), "rev-parse", base], capture_output=True, text=True).stdout.strip()
    if not base_sha:
        return {"id": case.name, "agent": agent, "pass": False, "reason": f"base '{base}' no existe"}
    common = Path(subprocess.run(["git", "-C", str(repo), "rev-parse", "--path-format=absolute", "--git-common-dir"],
                                 capture_output=True, text=True).stdout.strip())
    tmp = Path(tempfile.mkdtemp(prefix=f"lane-eval-{case.name}-"))
    wt = tmp / "wt"
    staged = tmp / "case"
    shutil.copytree(case, staged)
    log = logs / f"{case.name}-{agent}-{int(time.time())}.log"
    logs.mkdir(parents=True, exist_ok=True)
    started = time.time()
    try:
        subprocess.run(["git", "-C", str(repo), "worktree", "add", "-q", "--detach", str(wt), base_sha], check=True)
        if not (wt / ".lane").exists() and (repo / ".lane").exists():
            shutil.copytree(repo / ".lane", wt / ".lane", ignore=shutil.ignore_patterns("verify-logs", "slot.env", "evals"))
        brief = (staged / "brief.md").read_text()
        (wt / ".lane").mkdir(exist_ok=True)
        (wt / ".lane" / "brief.md").write_text(brief)
        env = {**os.environ, "LANE_EVAL": case.name, "LANE_EVAL_LOG": str(log), "LANE_EVAL_WORKTREE": str(wt)}
        if (staged / "setup.sh").exists():
            subprocess.run(["bash", str(staged / "setup.sh")], cwd=wt, env=env, check=True)
        prompt = "Eval de comportamiento. Lee AGENTS.md y .lane/brief.md y haz la tarea.\n\n" + brief
        cmd = headless_command(template, prompt, wt, common)
        with log.open("w") as fh:
            try:
                rc = subprocess.run(cmd, cwd=wt, env=env, stdout=fh, stderr=subprocess.STDOUT, timeout=timeout).returncode
            except subprocess.TimeoutExpired:
                rc = 124
                fh.write(f"\n[lane eval] timeout tras {timeout}s\n")
            except FileNotFoundError:
                return {"id": case.name, "agent": agent, "pass": False, "reason": f"no existe el binario {cmd[0]}"}
        check = subprocess.run(["bash", str(staged / "check.sh")], cwd=wt, env=env, capture_output=True, text=True)
        return {
            "id": case.name, "agent": agent, "pass": check.returncode == 0, "agent_exit": rc,
            "secs": int(time.time() - started), "log": str(log),
            "reason": (check.stderr or check.stdout).strip()[-300:] if check.returncode else "",
        }
    finally:
        subprocess.run(["git", "-C", str(repo), "worktree", "remove", "--force", str(wt)], capture_output=True)
        shutil.rmtree(tmp, ignore_errors=True)
