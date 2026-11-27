#!/usr/bin/env python3
"""Revision no es verificacion (punto 4): mide que hallazgos de review acaban cambiando el codigo.

Un revisor (agente, lente o persona) deja sus hallazgos en .lane/reviews/<sha>.json:

  {"sha": "<HEAD revisado>", "reviewer": "lente-seguridad",
   "findings": [{"id": "F1", "lens": "seguridad", "severity": "high", "file": "src/x.py",
                 "line": 42, "summary": "...", "refuted": false}]}

Un hallazgo no refutado cuenta como "actuado" si, entre el commit revisado y el HEAD final, cambio
alguna linea a +-WINDOW de la señalada (o el fichero, si no hay linea). Es una aproximacion
mecanica y barata: no dice si el arreglo fue bueno, dice si la lente movio codigo.

  lens_stats.py collect <worktree> [<head>]   JSON por hallazgo (lo llama `lane done`)
  lens_stats.py report <history.jsonl>        tabla por lente (lo llama `lane lens-stats`)
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from collections import defaultdict
from pathlib import Path

WINDOW = 5
HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+\d+(?:,\d+)? @@", re.M)


def _git(cwd: Path, *args: str) -> str:
    r = subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True)
    return r.stdout if r.returncode == 0 else ""


def touched(cwd: Path, base: str, head: str, path: str, line: int | None) -> bool:
    diff = _git(cwd, "diff", "-U0", f"{base}..{head}", "--", path)
    if not diff.strip():
        return False
    if line is None:
        return True
    lo, hi = line - WINDOW, line + WINDOW
    for m in HUNK.finditer(diff):
        start, count = int(m.group(1)), int(m.group(2) or 1)
        end = start + max(count, 1) - 1
        if start <= hi and end >= lo:
            return True
    return False


def collect(worktree: Path, head: str | None = None) -> list[dict]:
    head = head or _git(worktree, "rev-parse", "HEAD").strip()
    out = []
    for review_file in sorted((worktree / ".lane" / "reviews").glob("*.json")):
        try:
            review = json.loads(review_file.read_text())
        except json.JSONDecodeError:
            continue
        sha = review.get("sha", "")
        if not sha or not _git(worktree, "cat-file", "-t", sha).strip():
            continue
        for f in review.get("findings", []):
            refuted = bool(f.get("refuted"))
            acted = False
            if not refuted and f.get("file"):
                line = f.get("line")
                acted = touched(worktree, sha, head, f["file"], int(line) if isinstance(line, int) else None)
            out.append({
                "lens": f.get("lens") or review.get("reviewer") or "?",
                "severity": f.get("severity", "?"),
                "refuted": refuted,
                "acted": acted,
                "review_sha": sha[:12],
            })
    return out


def report(events: list[dict]) -> str:
    by: dict[str, dict[str, int]] = defaultdict(lambda: {"n": 0, "refuted": 0, "acted": 0, "high": 0})
    for e in events:
        b = by[e["lens"]]
        b["n"] += 1
        b["refuted"] += int(e["refuted"])
        b["acted"] += int(e["acted"])
        b["high"] += int(e.get("severity") == "high")
    if not by:
        return "Sin hallazgos registrados: los revisores escriben .lane/reviews/<sha>.json y lane done los cuenta."
    rows = [f"{'lente':<22} {'hallazgos':>9} {'refutados':>9} {'cambian codigo':>15} {'tasa':>6}"]
    advice = []
    for lens, b in sorted(by.items(), key=lambda kv: -kv[1]["acted"] / max(kv[1]["n"], 1)):
        rate = b["acted"] / b["n"]
        rows.append(f"{lens:<22} {b['n']:>9} {b['refuted']:>9} {b['acted']:>15} {rate:>5.0%}")
        if b["n"] >= 10 and rate < 0.1:
            advice.append(f"- {lens}: {b['n']} hallazgos y casi ninguno mueve codigo. Fusionala o quitala.")
        if b["n"] >= 10 and b["refuted"] / b["n"] > 0.5:
            advice.append(f"- {lens}: mas de la mitad de sus hallazgos se refutan. Endurece su criterio.")
    return "\n".join(rows + ([""] + advice if advice else []))


def main(argv: list[str]) -> int:
    if len(argv) >= 2 and argv[0] == "collect":
        print(json.dumps(collect(Path(argv[1]), argv[2] if len(argv) > 2 else None)))
        return 0
    if len(argv) == 2 and argv[0] == "report":
        path = Path(argv[1])
        events = []
        if path.exists():
            for ln in path.read_text().splitlines():
                try:
                    e = json.loads(ln)
                except json.JSONDecodeError:
                    continue
                if e.get("event") == "finding":
                    events.append(e)
        print(report(events))
        return 0
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
