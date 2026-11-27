#!/usr/bin/env python3
"""El ledger de errores de agentes cierra el bucle solo si cada regla "aplicada" tiene un control real.

Lee engineering/LEDGER.md. Cada entrada empieza por `### AE-NNN — titulo` (o MG-NNN) y lleva:

  - **Hecho:**    que paso
  - **Regla:**    lo que no debe repetirse, en una frase
  - **Control:**  lo que lo hace cumplir: rutas del repo, opcionalmente `fichero::nombre_de_test`
  - **Estado:**   abierto | aplicado | descartado

Falla si una entrada no tiene esos campos, si una "aplicada" no nombra ningun control, o si el
control nombrado no existe (fichero ausente, o el nombre no aparece en el fichero). Asi "aplicado"
no puede significar "lo escribi en un prompt".
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

sys.dont_write_bytecode = True  # no dejar __pycache__ en el repo
sys.path.insert(0, str(Path(__file__).resolve().parent))
import lanecfg  # noqa: E402

ENTRY = re.compile(r"^###\s+((?:AE|MG)-\d{3,})\b(.*)$", re.M)
FIELD = re.compile(r"^\s*-\s*\*\*(?P<k>[^*:]+):?\*\*:?\s*(?P<v>.*)$", re.M)
REQUIRED = ("Hecho", "Regla", "Control", "Estado")
REF = re.compile(r"`([^`]+)`")


def parse(text: str) -> list[tuple[str, dict[str, str]]]:
    text = re.sub(r"^```.*?^```", "", text, flags=re.M | re.S)  # los ejemplos de formato no son entradas
    heads = list(ENTRY.finditer(text))
    out = []
    for i, m in enumerate(heads):
        body = text[m.end() : heads[i + 1].start() if i + 1 < len(heads) else len(text)]
        fields = {f.group("k").strip(): f.group("v").strip() for f in FIELD.finditer(body)}
        out.append((m.group(1), fields))
    return out


def check_control(repo: Path, control: str) -> list[str]:
    refs = REF.findall(control)
    if not refs:
        return ["Control no nombra ningun fichero entre `comillas`"]
    errors = []
    for ref in refs:
        path, _, name = ref.partition("::")
        target = repo / path.strip()
        if not target.exists():
            errors.append(f"el control `{ref}` no existe")
        elif name and target.is_file() and name.strip() not in target.read_text(encoding="utf-8", errors="replace"):
            errors.append(f"`{name.strip()}` no aparece en {path.strip()}")
    return errors


def main(argv: list[str]) -> int:
    repo = lanecfg.repo_root()
    ledger = repo / (argv[0] if argv else "engineering/LEDGER.md")
    if not ledger.exists():
        print(f"check_ledger: no hay {ledger.relative_to(repo)}; nada que comprobar.")
        return 0
    entries = parse(ledger.read_text(encoding="utf-8"))
    problems: list[str] = []
    counts = {"abierto": 0, "aplicado": 0, "descartado": 0}
    for eid, fields in entries:
        missing = [k for k in REQUIRED if k not in fields]
        if missing:
            problems.append(f"{eid}: faltan campos {', '.join(missing)}")
            continue
        state = fields["Estado"].split()[0].lower().strip(".,;:") if fields["Estado"] else ""
        if state not in counts:
            problems.append(f"{eid}: Estado '{fields['Estado']}' no es abierto | aplicado | descartado")
            continue
        counts[state] += 1
        if state == "aplicado":
            problems += [f"{eid}: {e}" for e in check_control(repo, fields["Control"])]
    print(f"check_ledger: {len(entries)} entradas ({counts['aplicado']} aplicadas, {counts['abierto']} abiertas)")
    if problems:
        print("ROJO:", file=sys.stderr)
        for p in problems:
            print(f"  {p}", file=sys.stderr)
        print("help: un error pasa a 'aplicado' solo cuando hay un test, lint o script que lo impide; "
              "nombralo en Control como `ruta` o `ruta::nombre`.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
