#!/usr/bin/env python3
"""Una sola fuente de verdad y ningun agente con shell fuera del guard (punto 6: drift entre CLIs).

  check_harness.py            proyecto (paso 90-harness de verify): instrucciones y agentes del repo
  check_harness.py --global   maquina (lo usa `lane doctor`): hooks globales, instrucciones generadas
                              y copias de skills que hayan divergido

Fuentes y copias:
  - Instrucciones globales: <kit>/global/AGENTS.md. ~/.claude/CLAUDE.md la importa; ~/.codex/AGENTS.md
    lleva una copia generada entre marcas (Codex no importa ficheros) que tiene que coincidir.
  - Instrucciones del proyecto: AGENTS.md. CLAUDE.md del repo, si existe, la importa.
  - Guard: un unico <kit>/core/guard.py, enganchado en ~/.claude/settings.json, ~/.codex/hooks.json
    y en cada agente de Kiro (global o del repo) que tenga shell.
  - Skills: una skill con el mismo nombre en varios CLIs debe ser la misma (mismo SKILL.md).
"""

from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import lanecfg  # noqa: E402

KIT = Path(__file__).resolve().parent.parent
SHELL_TOOLS = {"shell", "execute_bash", "@builtin", "*"}
CODEX_BEGIN = "<!-- >>> lane (generado desde lane-kit/global/AGENTS.md; no editar: lane sync) -->"
CODEX_END = "<!-- <<< lane -->"
SKILL_DIRS = (".claude/skills", ".agents/skills", ".codex/skills", ".kiro/skills")


def _cmds(hooks: list) -> list[str]:
    out = []
    for h in hooks or []:
        if isinstance(h, dict):
            if "command" in h:
                out.append(str(h["command"]))
            out += _cmds(h.get("hooks", []))
    return out


def kiro_agents(folder: Path, label: Path) -> list[str]:
    problems = []
    for path in sorted(folder.glob("*.json")):
        try:
            agent = json.loads(path.read_text())
        except json.JSONDecodeError as exc:
            problems.append(f"{path}: JSON invalido ({exc})")
            continue
        if not set(agent.get("tools", [])) & SHELL_TOOLS:
            continue
        pre = (agent.get("hooks") or {}).get("preToolUse", [])
        if not any("guard.py" in c for c in _cmds(pre)):
            problems.append(f"{path.relative_to(label) if path.is_relative_to(label) else path}: agente de Kiro con shell sin guard en preToolUse")
    return problems


def claude_like_hook(path: Path) -> list[str]:
    if not path.exists():
        return [f"{path}: no existe; ese CLI correria sin guard (lane install)"]
    try:
        data = json.loads(path.read_text())
    except json.JSONDecodeError as exc:
        return [f"{path}: JSON invalido ({exc})"]
    for group in (data.get("hooks") or {}).get("PreToolUse", []):
        matcher = str(group.get("matcher", ""))
        if (not matcher or re.search(matcher, "Bash")) and any("guard.py" in c for c in _cmds(group.get("hooks", []))):
            return []
    return [f"{path}: ningun PreToolUse de Bash llama al guard"]


def codex_block(text: str) -> str | None:
    if CODEX_BEGIN not in text or CODEX_END not in text:
        return None
    return text.split(CODEX_BEGIN, 1)[1].split(CODEX_END, 1)[0].strip()


def global_checks(home: Path) -> list[str]:
    problems = []
    if (home / ".claude").is_dir():
        problems += claude_like_hook(home / ".claude" / "settings.json")
        md = home / ".claude" / "CLAUDE.md"
        if not md.exists() or "lane-kit/global/AGENTS.md" not in md.read_text() and ".lane/global/AGENTS.md" not in md.read_text():
            problems.append(f"{md}: no importa las instrucciones globales del kit (lane install)")
    if (home / ".codex").is_dir():
        problems += claude_like_hook(home / ".codex" / "hooks.json")
        md = home / ".codex" / "AGENTS.md"
        block = codex_block(md.read_text()) if md.exists() else None
        source = (KIT / "global" / "AGENTS.md").read_text().strip()
        if block is None:
            problems.append(f"{md}: falta el bloque generado de lane (lane sync)")
        elif block != source:
            problems.append(f"{md}: el bloque de lane diverge de global/AGENTS.md (lane sync)")
    if (home / ".kiro" / "agents").is_dir():
        problems += kiro_agents(home / ".kiro" / "agents", home)
    problems += skill_drift(home)
    return problems


def skill_drift(home: Path) -> list[str]:
    seen: dict[str, dict[str, Path]] = {}
    for rel in SKILL_DIRS:
        for skill in (home / rel).glob("*/SKILL.md"):
            digest = hashlib.sha256(skill.resolve().read_bytes()).hexdigest()[:12]
            seen.setdefault(skill.parent.name, {}).setdefault(digest, skill)
    return [
        f"skill '{name}' tiene {len(copies)} versiones distintas: "
        + ", ".join(str(p.parent) for p in copies.values())
        + " (enlaza todas a una sola fuente: lane install --skills-from <dir>)"
        for name, copies in sorted(seen.items())
        if len(copies) > 1
    ]


def project_checks(repo: Path) -> list[str]:
    problems = []
    if not (repo / "AGENTS.md").exists():
        problems.append("AGENTS.md no existe: es la unica fuente de instrucciones del proyecto para todos los CLIs")
    claude = repo / "CLAUDE.md"
    if claude.exists() and "@AGENTS.md" not in claude.read_text():
        problems.append("CLAUDE.md no importa @AGENTS.md: dos fuentes de instrucciones acaban divergiendo")
    if (repo / ".kiro" / "agents").is_dir():
        problems += kiro_agents(repo / ".kiro" / "agents", repo)
    for rel in (".claude/settings.json", ".claude/settings.local.json"):
        path = repo / rel
        if path.exists():
            try:
                data = json.loads(path.read_text())
            except json.JSONDecodeError as exc:
                problems.append(f"{rel}: JSON invalido ({exc})")
                continue
            if data.get("disableAllHooks"):
                problems.append(f"{rel}: disableAllHooks apaga tambien el guard global")
    return problems


def main(argv: list[str]) -> int:
    if "--global" in argv:
        problems = global_checks(Path.home())
        scope = "global"
    else:
        problems = project_checks(lanecfg.repo_root())
        scope = "proyecto"
    if problems:
        print(f"ROJO ({scope}):", file=sys.stderr)
        for p in problems:
            print(f"  {p}", file=sys.stderr)
        return 1
    print(f"check_harness ({scope}): una sola fuente de instrucciones y todo agente con shell pasa por el guard")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
