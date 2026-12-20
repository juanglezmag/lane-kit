#!/usr/bin/env python3
"""Lee .lane/lane.ini del repo actual. Lo usan verify.sh, stack.sh, guard.py y lane (solo stdlib, Python >= 3.10).

Uso desde shell:
  lanecfg.py get <seccion>.<clave> [defecto]
  lanecfg.py section <seccion>          # imprime clave=valor, una por linea
"""

from __future__ import annotations

import configparser
import subprocess
import sys
from pathlib import Path


def repo_root(start: Path | None = None) -> Path:
    here = start or Path.cwd()
    try:
        out = subprocess.run(
            ["git", "-C", str(here), "rev-parse", "--show-toplevel"], capture_output=True, text=True, check=True
        ).stdout.strip()
        return Path(out)
    except (subprocess.CalledProcessError, FileNotFoundError):
        return here


def load(root: Path | None = None) -> configparser.ConfigParser:
    cfg = configparser.ConfigParser(interpolation=None, inline_comment_prefixes=(";", "#"))
    cfg.optionxform = str  # respeta mayusculas de las claves (BACKEND=8000)
    path = (root or repo_root()) / ".lane" / "lane.ini"
    if path.exists():
        cfg.read(path, encoding="utf-8")
    return cfg


def get(cfg: configparser.ConfigParser, dotted: str, default: str = "") -> str:
    section, _, key = dotted.partition(".")
    return cfg.get(section, key, fallback=default).strip()


def as_list(value: str) -> list[str]:
    return [v.strip() for v in value.replace("\n", ",").split(",") if v.strip()]


def as_map(value: str) -> dict[str, str]:
    """'BACKEND=8000, FRONTEND=8080' -> {'BACKEND': '8000', 'FRONTEND': '8080'}."""
    out: dict[str, str] = {}
    for item in as_list(value):
        k, _, v = item.partition("=")
        if k.strip() and v.strip():
            out[k.strip()] = v.strip()
    return out


def as_bool(value: str, default: bool = False) -> bool:
    v = value.strip().lower()
    if not v:
        return default
    if v in {"1", "true", "yes", "on", "si"}:
        return True
    if v in {"0", "false", "no", "off"}:
        return False
    raise ValueError(f"no es un booleano: {value!r}")


MUX_BACKENDS = ("auto", "tmux", "rex")


def mux_settings(cfg: configparser.ConfigParser) -> dict:
    """[mux] validado. backend: auto | tmux | rex (auto por defecto). diff_split: bool (false por defecto)."""
    backend = (get(cfg, "mux.backend", "auto") or "auto").lower()
    if backend not in MUX_BACKENDS:
        raise SystemExit(f"error: [mux] backend = {backend} no vale ({' | '.join(MUX_BACKENDS)})")
    try:
        diff_split = as_bool(get(cfg, "mux.diff_split"))
    except ValueError as e:
        raise SystemExit(f"error: [mux] diff_split: {e}") from None
    return {"backend": backend, "diff_split": diff_split}


def main(argv: list[str]) -> int:
    if len(argv) >= 2 and argv[0] == "get":
        print(get(load(), argv[1], argv[2] if len(argv) > 2 else ""))
        return 0
    if len(argv) == 2 and argv[0] == "section":
        cfg = load()
        if cfg.has_section(argv[1]):
            for k, v in cfg.items(argv[1]):
                print(f"{k}={v.strip()}")
        return 0
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
