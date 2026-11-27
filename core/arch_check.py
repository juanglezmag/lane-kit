#!/usr/bin/env python3
"""Comprueba que las dependencias entre capas apuntan hacia dentro (EC-01, nivel A).

Lee [arch] de .lane/lane.ini:

  [arch]
  root = src                          ; carpeta donde viven las capas
  layers = domain, application, infrastructure
  package_prefix = src                ; opcional: prefijo de import a quitar (from src.domain import x)
  allow.domain = pydantic, typing_extensions
  allow.application = domain, pydantic
  allow.infrastructure = *            ; * = puede importar cualquier cosa
  baseline = .lane/arch-baseline.txt  ; deuda legacy registrada

Un fichero de la capa L puede importar: la stdlib, su propia capa y lo que diga allow.L.
Importar otra capa (o un paquete de terceros) que no este en allow.L es una violacion.

Legacy sin cero violaciones: las violaciones registradas en la baseline no rompen; una nueva si.
La identidad es fichero + modulo importado (no el numero de linea), asi que mover codigo no la
cambia. La baseline solo puede encoger:

  lane arch                    comprueba (exit 1 si hay violaciones nuevas)
  lane arch --init-baseline    primera vez: registra la deuda actual
  lane arch --shrink-baseline  quita de la baseline lo que ya esta arreglado
"""

from __future__ import annotations

import ast
import sys
from pathlib import Path

sys.dont_write_bytecode = True  # no dejar __pycache__ en el repo
sys.path.insert(0, str(Path(__file__).resolve().parent))
import lanecfg  # noqa: E402

STDLIB = set(sys.stdlib_module_names) | {"__future__"}


def imports_of(path: Path, root: Path) -> list[str]:
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    except SyntaxError as exc:
        raise SystemExit(f"error: {path}: no parsea ({exc.msg}, linea {exc.lineno})") from exc
    package = list(path.relative_to(root).with_suffix("").parts)
    if package[-1] == "__init__":
        package = package[:-1]
    else:
        package = package[:-1]
    out: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            out.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                base = package[: len(package) - (node.level - 1)] if node.level > 1 else package
                mod = ".".join([*base, node.module] if node.module else base)
                out.append(mod)
            elif node.module:
                out.append(node.module)
    return out


def violations(repo: Path, root: Path, layers: list[str], allow: dict[str, list[str]], prefix: str) -> set[str]:
    found: set[str] = set()
    for layer in layers:
        layer_dir = root / layer
        if not layer_dir.is_dir():
            continue
        allowed = set(allow.get(layer, []))
        if "*" in allowed:
            continue
        for path in sorted(layer_dir.rglob("*.py")):
            for module in imports_of(path, root):
                name = module
                if prefix and (name == prefix or name.startswith(prefix + ".")):
                    name = name[len(prefix) + 1 :]
                top = name.split(".")[0]
                if not top or top in STDLIB or top == layer or top in allowed:
                    continue
                found.add(f"{path.relative_to(repo)}: {layer} -> {name}")
    return found


def main(argv: list[str]) -> int:
    repo = lanecfg.repo_root()
    cfg = lanecfg.load(repo)
    if not cfg.has_section("arch"):
        print("arch_check: sin seccion [arch] en .lane/lane.ini; nada que comprobar.")
        return 0
    root = repo / lanecfg.get(cfg, "arch.root", "src")
    layers = lanecfg.as_list(lanecfg.get(cfg, "arch.layers"))
    prefix = lanecfg.get(cfg, "arch.package_prefix")
    allow = {layer: lanecfg.as_list(lanecfg.get(cfg, f"arch.allow.{layer}")) for layer in layers}
    baseline_path = repo / lanecfg.get(cfg, "arch.baseline", ".lane/arch-baseline.txt")
    if not layers:
        print("error: [arch] layers esta vacio", file=sys.stderr)
        return 2
    missing = [layer for layer in layers if not (root / layer).is_dir()]
    if len(missing) == len(layers):
        print(f"error: ninguna capa existe bajo {root} ({', '.join(layers)}). Revisa [arch] root.", file=sys.stderr)
        return 2

    current = violations(repo, root, layers, allow, prefix)
    baseline = set()
    if baseline_path.exists():
        baseline = {ln.strip() for ln in baseline_path.read_text().splitlines() if ln.strip() and not ln.startswith("#")}

    if "--init-baseline" in argv:
        if baseline:
            print(f"error: {baseline_path} ya existe; la baseline solo encoge (--shrink-baseline).", file=sys.stderr)
            return 2
        baseline_path.parent.mkdir(parents=True, exist_ok=True)
        baseline_path.write_text("# deuda de arquitectura registrada; solo puede encoger\n" + "".join(f"{v}\n" for v in sorted(current)))
        print(f"baseline creada con {len(current)} violaciones: {baseline_path}")
        return 0
    if "--shrink-baseline" in argv:
        kept = baseline & current
        baseline_path.write_text("# deuda de arquitectura registrada; solo puede encoger\n" + "".join(f"{v}\n" for v in sorted(kept)))
        print(f"baseline: {len(baseline)} -> {len(kept)} entradas")
        return 0

    new = sorted(current - baseline)
    fixed = sorted(baseline - current)
    print(f"arch_check: {len(current)} violaciones ({len(current & baseline)} en baseline, {len(new)} nuevas)")
    if fixed:
        print(f"  {len(fixed)} entradas de la baseline ya no ocurren: ejecuta lane arch --shrink-baseline")
    if new:
        print("ROJO: dependencias que apuntan hacia fuera:", file=sys.stderr)
        for v in new:
            print(f"  {v}", file=sys.stderr)
        print(
            "help: mueve la dependencia tras un puerto de la capa interior y pon el adapter en la exterior; "
            "si es una excepcion aceptada, registrala en engineering/EXCEPTIONS.md y anadela a la baseline a mano.",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
