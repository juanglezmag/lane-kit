"""Instalacion global (una vez por maquina) e inicializacion por proyecto. Lo usa bin/lane.

Global (`install.sh` / `lane install`):
  ~/.lane                -> enlace al kit (LANE_HOME)
  ~/.local/bin/lane      -> enlace a bin/lane
  ~/.claude/settings.json   + hook PreToolUse(Bash) -> guard     ~/.claude/CLAUDE.md  + @global/AGENTS.md
  ~/.codex/hooks.json       + hook PreToolUse(Bash) -> guard     ~/.codex/AGENTS.md   + bloque generado
  ~/.kiro/agents/lane.json  agente generico con el guard
  --skills-from DIR      enlaza cada skill de DIR en los demas CLIs (una sola fuente)

Proyecto (`lane init`): .lane/ (config, verify.d), AGENTS.md del proyecto, CLAUDE.md -> @AGENTS.md,
recetas de verify y, si se pide, engineering/. No pisa nada existente.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

KIT = Path(__file__).resolve().parent.parent
CODEX_BEGIN = "<!-- >>> lane (generado desde lane-kit/global/AGENTS.md; no editar: lane sync) -->"
CODEX_END = "<!-- <<< lane -->"
RECIPE_ORDER = {"python-lint": 10, "python-tests": 20, "arch": 30, "node": 40, "runtime-compose": 50}
CLIS = ("claude", "codex", "kiro")


def lane_home() -> Path:
    return Path(os.environ.get("LANE_HOME", Path.home() / ".lane"))


def _guard_cmd() -> str:
    return f'python3 "{lane_home()}/core/guard.py"'


def _merge_hook(path: Path, matcher: str) -> str:
    data = json.loads(path.read_text() or "{}") if path.exists() else {}
    hooks = data.setdefault("hooks", {}).setdefault("PreToolUse", [])
    if "guard.py" in json.dumps(hooks):
        return f"{path}: ya tenia el guard"
    hooks.insert(0, {"matcher": matcher, "hooks": [{"type": "command", "command": _guard_cmd(), "timeout": 10}]})
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2) + "\n")
    return f"{path}: hook del guard anadido"


def _codex_block() -> str:
    return f"{CODEX_BEGIN}\n{(KIT / 'global' / 'AGENTS.md').read_text().strip()}\n{CODEX_END}\n"


def sync_generated(home: Path, clis: tuple[str, ...]) -> list[str]:
    """Regenera las copias que no pueden ser imports (Codex no importa ficheros; Kiro lleva rutas)."""
    out = []
    if "codex" in clis:
        md = home / ".codex" / "AGENTS.md"
        md.parent.mkdir(parents=True, exist_ok=True)
        text = md.read_text() if md.exists() else ""
        if CODEX_BEGIN in text and CODEX_END in text:
            before, rest = text.split(CODEX_BEGIN, 1)
            after = rest.split(CODEX_END, 1)[1].lstrip("\n")
            text = before + _codex_block() + after
        else:
            text = (text.rstrip() + "\n\n" if text.strip() else "") + _codex_block()
        md.write_text(text)
        out.append(f"{md}: bloque de lane regenerado")
    if "kiro" in clis:
        agent = home / ".kiro" / "agents" / "lane.json"
        agent.parent.mkdir(parents=True, exist_ok=True)
        agent.write_text((KIT / "global" / "kiro-lane.json").read_text().replace("{{LANE_HOME}}", str(lane_home())))
        out.append(f"{agent}: agente lane regenerado")
    return out


def install_global(args: list[str]) -> int:
    home = Path.home()
    only = next((a.split("=", 1)[1] for a in args if a.startswith("--only=")), "")
    clis = tuple(c for c in CLIS if (not only or c in only.split(",")) and (only or (home / f".{c}").is_dir() or shutil.which(c if c != "kiro" else "kiro-cli")))
    msgs = []

    target = lane_home()
    if target.resolve() != KIT:
        if target.is_symlink():
            target.unlink()
        if target.exists():
            msgs.append(f"aviso: {target} existe y no es un enlace al kit; no lo toco (exporta LANE_HOME)")
        else:
            target.symlink_to(KIT)
            msgs.append(f"{target} -> {KIT}")
    if "--no-bin" not in args:
        binp = home / ".local" / "bin" / "lane"
        binp.parent.mkdir(parents=True, exist_ok=True)
        if binp.is_symlink():
            binp.unlink()
        if not binp.exists():
            binp.symlink_to(KIT / "bin" / "lane")
            msgs.append(f"{binp} -> bin/lane")
        if str(binp.parent) not in os.environ.get("PATH", "").split(":"):
            msgs.append(f'añade al PATH: export PATH="{binp.parent}:$PATH"')

    if "claude" in clis:
        msgs.append(_merge_hook(home / ".claude" / "settings.json", "Bash"))
        md = home / ".claude" / "CLAUDE.md"
        line = f"@{lane_home()}/global/AGENTS.md"
        text = md.read_text() if md.exists() else ""
        if line not in text:
            md.write_text(line + "\n" + ("\n" + text if text else ""))
            msgs.append(f"{md}: importa el protocolo global")
    if "codex" in clis:
        msgs.append(_merge_hook(home / ".codex" / "hooks.json", "^Bash$"))
    msgs += sync_generated(home, clis)

    skills_from = next((a.split("=", 1)[1] for a in args if a.startswith("--skills-from=")), "")
    if skills_from:
        msgs += link_skills(Path(skills_from).expanduser(), home)

    print(f"lane global: {', '.join(clis) or 'ningun CLI detectado'}")
    for m in msgs:
        print(f"  {m}")
    print("\nSiguiente: en cada repo, `lane init` y despues `lane doctor`.")
    if "codex" in clis:
        print("Codex pide confiar en hooks nuevos: abre codex y ejecuta /hooks.")
    return 0


def link_skills(source: Path, home: Path) -> list[str]:
    out, linked, conflicts = [], 0, []
    for rel in (".claude/skills", ".agents/skills", ".kiro/skills"):
        dest = home / rel
        if dest.resolve() == source.resolve():
            continue
        dest.mkdir(parents=True, exist_ok=True)
        for skill in sorted(source.glob("*/SKILL.md")):
            link = dest / skill.parent.name
            if link.is_symlink() and link.resolve() == skill.parent.resolve():
                continue
            if link.exists() or link.is_symlink():
                conflicts.append(str(link))
                continue
            link.symlink_to(skill.parent.resolve())
            linked += 1
    out.append(f"skills: {linked} enlaces nuevos desde {source}")
    if conflicts:
        out.append(f"skills: {len(conflicts)} ya existen con otra fuente (no las toco; lane doctor dira si divergen): "
                   + ", ".join(conflicts[:5]) + (" ..." if len(conflicts) > 5 else ""))
    return out


def _git(repo: Path, *args: str) -> str:
    r = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True)
    return r.stdout.strip() if r.returncode == 0 else ""


def detect_base(repo: Path) -> str:
    head = _git(repo, "symbolic-ref", "--short", "refs/remotes/origin/HEAD")
    if head:
        return head.removeprefix("origin/")
    for c in ("develop", "main", "master"):
        if _git(repo, "rev-parse", "--verify", "-q", f"refs/remotes/origin/{c}") or _git(repo, "rev-parse", "--verify", "-q", f"refs/heads/{c}"):
            return c
    return "main"


def _opt(args: list[str], name: str, default: str = "") -> str:
    for i, a in enumerate(args):
        if a == name and i + 1 < len(args):
            return args[i + 1]
        if a.startswith(name + "="):
            return a.split("=", 1)[1]
    return default


def recipes() -> dict[str, str]:
    out = {}
    for f in sorted((KIT / "recipes" / "verify").glob("*.sh")):
        desc = next((ln.split("lane:recipe", 1)[1].strip() for ln in f.read_text().splitlines() if "lane:recipe" in ln), "")
        out[f.stem] = desc
    return out


def init_project(args: list[str]) -> int:
    top = _git(Path.cwd(), "rev-parse", "--show-toplevel")
    if not top:
        print("error: lane init se ejecuta dentro de un repo git")
        return 2
    repo = Path(top)
    values = {
        "NAME": _opt(args, "--name", repo.name),
        "BASE": _opt(args, "--base", detect_base(repo)),
        "PREFIX": _opt(args, "--prefix", ""),
        "AGENT": _opt(args, "--agent", "claude"),
    }
    wanted = [r for r in _opt(args, "--recipe", "").split(",") if r]
    unknown = [r for r in wanted if r not in recipes()]
    if unknown:
        print(f"error: recetas desconocidas {', '.join(unknown)}. Hay: {', '.join(recipes())}")
        return 2
    files: dict[str, Path] = {p.relative_to(KIT / "project").as_posix(): p for p in (KIT / "project").rglob("*") if p.is_file()}
    for r in wanted:
        files[f".lane/verify.d/{RECIPE_ORDER.get(r, 60):02d}-{r}.sh"] = KIT / "recipes" / "verify" / f"{r}.sh"
    if "--engineering" in args:
        for p in (KIT / "recipes" / "engineering").glob("*.md"):
            files[f"engineering/{p.name}"] = p
    if "--vendor" in args:
        for p in (KIT / "core").glob("*"):
            if p.is_file() and p.suffix in {".py", ".sh"} and p.name != "setup.py":
                files[f".lane/core/{p.name}"] = p

    created, skipped, notes = [], [], []
    for rel, src in sorted(files.items()):
        dst = repo / rel
        if dst.exists() and "--force" not in args:
            skipped.append(rel)
            continue
        dst.parent.mkdir(parents=True, exist_ok=True)
        text = src.read_text(encoding="utf-8")
        for k, v in values.items():
            text = text.replace("{{" + k + "}}", v)
        dst.write_text(text, encoding="utf-8")
        if rel.endswith((".sh", ".py")):
            dst.chmod(0o755)
        created.append(rel)
    claude = repo / "CLAUDE.md"
    if not claude.exists():
        claude.write_text("@AGENTS.md\n")
        created.append("CLAUDE.md")
    elif "@AGENTS.md" not in claude.read_text():
        claude.write_text("@AGENTS.md\n\n" + claude.read_text())
        notes.append("CLAUDE.md: @AGENTS.md anadido al principio; mueve sus reglas a AGENTS.md")

    if "--personal" in args:
        common = Path(_git(repo, "rev-parse", "--path-format=absolute", "--git-common-dir"))
        roots = sorted({r.split("/")[0] if r.split("/")[0] in {".lane", "engineering"} else r for r in created})
        exclude = common / "info" / "exclude"
        exclude.parent.mkdir(parents=True, exist_ok=True)
        lines = exclude.read_text().splitlines() if exclude.exists() else []
        if "# >>> lane (modo personal)" not in lines:
            exclude.write_text("\n".join([*lines, "# >>> lane (modo personal)", *[f"/{r}" for r in roots], "# <<< lane"]) + "\n")
        (common / "lane-personal").write_text("\n".join(roots) + "\n")
        notes.append("modo personal: fuera de git; lane new lo copia a cada carril")

    print(f"lane init en {repo} · base {values['BASE']} · agente {values['AGENT']}")
    print(f"  creados: {len(created)}" + (f" · ya existian: {', '.join(skipped)}" if skipped else ""))
    for n in notes:
        print(f"  {n}")
    print("\nSiguiente: rellena AGENTS.md, ajusta .lane/lane.ini ([verify] runtime_paths, [stack], [arch]) y `lane verify`.")
    if not wanted:
        print(f"Recetas de verify: lane init --recipe <{'|'.join(recipes())}>")
    return 0
