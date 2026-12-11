#!/usr/bin/env python3
"""Hook PreToolUse comun a Claude Code, Codex y Kiro: bloquea lo irreversible y deja pasar lo demas.

Lee el evento JSON por stdin. Exit 0 permite la llamada; exit 2 la bloquea y el motivo (stderr)
le llega al modelo. Los tres CLIs aceptan exit 2 + stderr como bloqueo.

  Claude Code / Codex: {"tool_name": "Bash", "tool_input": {"command": ...}, "cwd": ...}
  Kiro:                {"tool_name": "shell" | "execute_bash", "tool_input": {"command", "working_dir"}}
  Kiro (AWS nativo):   {"tool_name": "use_aws", "tool_input": {"service_name", "operation_name", ...}}

Falla cerrado: entrada ilegible, comandos dinamicos que no puede leer o un error interno bloquean.
Las herramientas que no son shell (editar ficheros, leer) pasan: son reversibles con git.

Reglas del proyecto en .lane/lane.ini, seccion [guard]:
  aws = deny | readonly | allow          (por defecto readonly; --aws-readonly fuerza readonly)
  deny.<n> = <regex> => <motivo>         (se aplica al comando completo)
"""

from __future__ import annotations

import json
import os
import re
import shlex
import sys
from collections.abc import Callable
from contextvars import ContextVar
from pathlib import Path

sys.dont_write_bytecode = True  # no dejar __pycache__ en el repo
sys.path.insert(0, str(Path(__file__).resolve().parent))
import lanecfg  # noqa: E402

SHELL_TOOLS = {"Bash", "bash", "shell", "execute_bash", "executeBash", "exec_command"}
AWS_TOOLS = {"use_aws"}

_AWS_MODE: ContextVar[str] = ContextVar("aws_mode", default="deny")
_CWD: ContextVar[str | None] = ContextVar("cwd", default=None)

MAX_DEPTH = 8
SEPARATORS = {";", "&&", "||", "|", "|&", "&", "\n", "(", ")", ";;"}
PUNCTUATION = set(";&|()<>\n")
REDIRECTS = {">", ">>", "<", "<<", "<<-", "<<<", ">&", "<&", "&>", "&>>", ">|"}
SHELLS = {"bash", "sh", "zsh", "dash", "ksh"}
INTERPRETERS = ("python", "node", "ruby", "perl")
PASSTHROUGH_WRAPPERS = {"nohup", "time", "command", "exec", "builtin", "stdbuf", "nice", "ionice"}
SHELL_KEYWORDS = {"if", "then", "else", "elif", "while", "until", "do", "!", "{", "}"}
DANGEROUS_INLINE_CODE = re.compile(
    r"rmtree|os\.remove|os\.unlink|\.unlink\(|os\.rmdir|os\.system|os\.popen|subprocess|"
    r"child_process|rmSync|unlinkSync|rimraf|FileUtils\.rm"
)
HEREDOC = re.compile(r"<<(-?)[ \t]*(['\"]?)([A-Za-z_][A-Za-z0-9_]*)\2")


class Blocked(Exception):
    pass


REWRITE_AS_FILE = (
    "Si es un script de varias lineas, crea el fichero con tu herramienta de escritura de ficheros "
    "(no con cat/heredoc) y ejecutalo con una sola llamada, p. ej. `python3 /tmp/x.py`."
)
REWRITE_LITERAL = (
    "Escribe el comando literal en la llamada, sin guardarlo en una variable ni construirlo con $VAR: "
    "el guard solo aprueba lo que puede leer."
)


class NotInspectable(Blocked):
    """El guard no puede leer el comando. No es una accion prohibida: el arreglo es reescribirlo."""

    def __init__(self, reason: str, fix: str) -> None:
        super().__init__(reason)
        self.fix = fix


# ── API ─────────────────────────────────────────────────────────────────────


def check(command: str, *, aws: str = "deny", project_rules: list[tuple[re.Pattern[str], str]] | None = None) -> None:
    """Lanza Blocked con el motivo si el comando, o algo anidado en el, es irreversible."""
    token = _AWS_MODE.set(aws)
    try:
        if project_rules:
            # Las reglas del proyecto miran el comando sin el contenido de los heredocs que son
            # ficheros (un README que menciona `pip install` no es un pip install).
            visible, heredocs = _split_heredocs(command)
            visible += "".join("\n" + body for consumer, body, _ in heredocs if consumer in SHELLS)
            for pattern, reason in project_rules:
                if pattern.search(visible):
                    raise Blocked(reason)
        _check(command, depth=0)
    finally:
        _AWS_MODE.reset(token)


def _check(command: str, depth: int) -> None:
    if depth > MAX_DEPTH:
        raise Blocked("anidamiento demasiado profundo")
    command, heredocs = _split_heredocs(command)
    for consumer, body, expands in heredocs:
        _check_heredoc(consumer, body, expands, depth)
    for inner in _substitutions(command):
        _check(inner, depth + 1)
    for argv in _segments(command):
        _check_argv(argv, depth)


# ── heredocs ────────────────────────────────────────────────────────────────


def _split_heredocs(command: str) -> tuple[str, list[tuple[str, str, bool]]]:
    """Separa los cuerpos de heredoc del comando.

    Devuelve el comando sin cuerpos y, por heredoc, (consumidor, cuerpo, expande). El cuerpo de
    `cat > f <<'EOF'` es contenido de un fichero, no comandos: tratarlo como comandos daba falsos
    bloqueos (una linea `dd = 2` en un .py se leia como el comando dd).
    """
    if "<<" not in command:
        return command, []
    lines = command.split("\n")
    out: list[str] = []
    found: list[tuple[str, str, bool]] = []
    i = 0
    while i < len(lines):
        line = lines[i]
        out.append(line)
        i += 1
        for m in HEREDOC.finditer(line):
            if line[m.start() : m.start() + 3] == "<<<":
                continue
            strip_tabs, quote, word = m.group(1) == "-", m.group(2), m.group(3)
            body: list[str] = []
            closed = False
            while i < len(lines):
                candidate = lines[i].lstrip("\t") if strip_tabs else lines[i]
                i += 1
                if candidate == word:
                    closed = True
                    break
                body.append(lines[i - 1])
            if not closed:
                raise NotInspectable(f"heredoc {word} sin cerrar", REWRITE_AS_FILE)
            found.append((_heredoc_consumer(line[: m.start()]), "\n".join(body), not quote))
    return "\n".join(out), found


def _heredoc_consumer(prefix: str) -> str:
    """Nombre del comando que recibe el heredoc (lo que hay antes de `<<` en su segmento)."""
    segment = re.split(r"&&|\|\||[;|&(]", prefix)[-1]
    try:
        argv = _strip_prefixes(shlex.split(segment))
    except ValueError:
        return ""
    return os.path.basename(argv[0]) if argv else ""


def _check_heredoc(consumer: str, body: str, expands: bool, depth: int) -> None:
    if consumer in SHELLS:
        _check(body, depth + 1)
        return
    if consumer.startswith(INTERPRETERS) and DANGEROUS_INLINE_CODE.search(body):
        raise Blocked(f"{consumer} con codigo que borra archivos o lanza procesos")
    if expands:
        # Sin comillas en el delimitador, $(...) y `...` del cuerpo se ejecutan.
        for inner in _substitutions(body):
            _check(inner, depth + 1)


# ── parseo ──────────────────────────────────────────────────────────────────


def _substitutions(command: str) -> list[str]:
    found: list[str] = []
    i = 0
    in_single = False
    while i < len(command):
        ch = command[i]
        if ch == "'" and not in_single:
            in_single = True
            i += 1
            continue
        if in_single:
            in_single = ch != "'"
            i += 1
            continue
        if ch == "\\":
            i += 2
            continue
        if ch == "`":
            end = command.find("`", i + 1)
            if end == -1:
                raise Blocked("backtick sin cerrar")
            found.append(command[i + 1 : end])
            i = end + 1
            continue
        if ch in "$<>" and command[i + 1 : i + 2] == "(":
            if ch == "$" and command[i + 2 : i + 3] == "(":
                i += 3  # $(( aritmetica ))
                continue
            level, j = 1, i + 2
            while j < len(command) and level:
                level += {"(": 1, ")": -1}.get(command[j], 0)
                j += 1
            if level:
                raise Blocked("sustitucion sin cerrar")
            found.append(command[i + 2 : j - 1])
            i = j
            continue
        i += 1
    return found


def _segments(command: str) -> list[list[str]]:
    lexer = shlex.shlex(command, posix=True, punctuation_chars=";&|()<>\n")
    lexer.whitespace = " \t\r"
    lexer.whitespace_split = True
    lexer.commenters = ""
    try:
        tokens = list(lexer)
    except ValueError as exc:
        raise NotInspectable(f"comando no parseable ({exc})", REWRITE_AS_FILE) from exc

    segments: list[list[str]] = []
    current: list[str] = []
    skip_next = False
    for tok in tokens:
        if skip_next:
            skip_next = False
            continue
        if tok in SEPARATORS:
            if current:
                segments.append(current)
            current = []
        elif tok in REDIRECTS or re.fullmatch(r"\d*[<>]+-?&?", tok):
            skip_next = not tok.endswith("&")
        elif set(tok) <= PUNCTUATION:
            if current:
                segments.append(current)
            current = []
        elif tok != "$":
            current.append(tok)
    if current:
        segments.append(current)
    return segments


def _strip_prefixes(argv: list[str]) -> list[str]:
    while argv:
        head = os.path.basename(argv[0])
        if argv[0] in SHELL_KEYWORDS:
            argv = argv[1:]
        elif re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*=.*", argv[0]):
            argv = argv[1:]
        elif head == "env":
            argv = argv[1:]
            while argv and (argv[0].startswith("-") or "=" in argv[0]):
                argv = argv[1:]
        elif head == "timeout":
            argv = argv[1:]
            while argv and argv[0].startswith("-"):
                argv = argv[1:]
            argv = argv[1:]
        elif head in PASSTHROUGH_WRAPPERS:
            argv = argv[1:]
            while argv and argv[0].startswith("-"):
                argv = argv[2:] if argv[0] in {"-n", "-c"} else argv[1:]
        else:
            return argv
    return argv


def _check_argv(argv: list[str], depth: int) -> None:
    argv = _strip_prefixes(argv)
    if not argv:
        return
    if "$" in argv[0]:
        raise NotInspectable(f"comando dinamico no inspeccionable: {argv[0]}", REWRITE_LITERAL)
    name = os.path.basename(argv[0])
    rule = RULES.get(name)
    if rule is None and name.startswith("python"):
        rule = _python
    if rule is None and name.startswith("mkfs"):
        raise Blocked("formatea un dispositivo")
    if rule is not None:
        rule(argv, depth)


def _flags(args: list[str]) -> set[str]:
    out: set[str] = set()
    for a in args:
        if a.startswith("--"):
            out.add(a.split("=", 1)[0])
        elif a.startswith("-") and len(a) > 1:
            out.update(f"-{c}" for c in a[1:])
    return out


def _after_options(args: list[str], with_value: set[str]) -> list[str]:
    while args and args[0].startswith("-"):
        args = args[2:] if args[0] in with_value else args[1:]
    return args


def _deny(reason: str) -> Callable[[list[str], int], None]:
    def rule(argv: list[str], depth: int) -> None:
        raise Blocked(reason)

    return rule


# ── reglas ──────────────────────────────────────────────────────────────────


def _git(argv: list[str], depth: int) -> None:
    args = _after_options(argv[1:], {"-C", "-c", "--git-dir", "--work-tree", "--namespace"})
    if not args:
        return
    sub, rest = args[0], args[1:]
    flags = _flags(rest)
    if sub == "push":
        raise Blocked("git push publica en el remoto; lo decide el operador")
    if sub == "reset" and flags & {"--hard", "--merge", "--keep"}:
        raise Blocked("git reset --hard descarta cambios")
    if sub == "clean" and not flags & {"-n", "--dry-run"}:
        raise Blocked("git clean borra archivos sin versionar")
    if sub == "commit" and "--amend" in flags:
        raise Blocked("git commit --amend reescribe historia")
    if sub == "rebase":
        raise Blocked("git rebase reescribe historia; integra con merge o pide al operador")
    if sub == "branch" and ("-D" in flags or (flags & {"-d", "--delete"} and flags & {"-f", "--force"})):
        raise Blocked("git branch -D borra una rama sin comprobar merge")
    if sub == "worktree" and rest[:1] == ["remove"] and flags & {"-f", "--force"}:
        raise Blocked("git worktree remove --force pierde cambios")
    if sub == "worktree" and rest[:1] in (["remove"], ["prune"]):
        raise Blocked(f"git worktree {rest[0]}: los carriles los cierra el operador con `lane done`")
    if sub == "stash" and rest[:1] and rest[0] in {"drop", "clear"}:
        raise Blocked("git stash drop/clear pierde cambios")
    if sub in {"filter-branch", "filter-repo"} or (sub == "reflog" and rest[:1] in (["expire"], ["delete"])):
        raise Blocked(f"git {sub} reescribe historia")
    if sub == "update-ref" and "-d" in flags:
        raise Blocked("git update-ref -d borra una referencia")
    if sub in {"checkout", "restore"} and ({".", ":/", "*"} & set(rest)) and not flags & {"--staged", "-S"}:
        raise Blocked(f"git {sub} . descarta todos los cambios sin commitear; nombra los ficheros concretos")


def _rm(argv: list[str], depth: int) -> None:
    if _flags(argv[1:]) & {"-r", "-R", "--recursive"}:
        raise Blocked("rm recursivo")


def _shell(argv: list[str], depth: int) -> None:
    args = argv[1:]
    for i, a in enumerate(args):
        if a.startswith("-") and not a.startswith("--") and "c" in a[1:]:
            if i + 1 >= len(args):
                raise Blocked(f"{argv[0]} -c sin comando")
            _check(args[i + 1], depth + 1)
            return
        if not a.startswith("-"):
            return  # bash script.sh: el script es un fichero del repo, revisable
    raise NotInspectable(f"{argv[0]} leyendo comandos de stdin", REWRITE_AS_FILE)


def _eval(argv: list[str], depth: int) -> None:
    _check(" ".join(argv[1:]), depth + 1)


def _python(argv: list[str], depth: int) -> None:
    args = argv[1:]
    for i, a in enumerate(args):
        if os.path.basename(a) == "manage.py":
            _manage_py(args[i + 1 :])
            return
        if a == "-c" and i + 1 < len(args):
            if DANGEROUS_INLINE_CODE.search(args[i + 1]):
                raise Blocked("codigo inline que borra archivos o lanza procesos")
            return
        if a == "-m" and i + 1 < len(args):
            if args[i + 1] in {"pip"} and args[i + 2 : i + 3] == ["uninstall"]:
                raise Blocked("pip uninstall cambia el entorno")
            return
        if not a.startswith("-"):
            return


def _manage_py(args: list[str]) -> None:
    sub = next((a for a in args if not a.startswith("-")), "")
    if sub in {"migrate", "flush", "sqlflush", "reset_db", "dbshell"}:
        raise Blocked(f"manage.py {sub} modifica la base de datos")


def _node(argv: list[str], depth: int) -> None:
    args = argv[1:]
    for i, a in enumerate(args):
        if a in {"-e", "--eval", "-p", "--print"} and i + 1 < len(args):
            if DANGEROUS_INLINE_CODE.search(args[i + 1]):
                raise Blocked("codigo inline que borra archivos o lanza procesos")
            return


def _find(argv: list[str], depth: int) -> None:
    args = argv[1:]
    if "-delete" in args:
        raise Blocked("find -delete borra archivos")
    for i, a in enumerate(args):
        if a in {"-exec", "-execdir", "-ok", "-okdir"}:
            inner: list[str] = []
            for b in args[i + 1 :]:
                if b in {";", "+", "\\;"}:
                    break
                inner.append(b)
            _check_argv(inner, depth + 1)


def _xargs(argv: list[str], depth: int) -> None:
    with_value = {"-n", "-I", "-P", "-L", "-d", "-E", "-s", "-a", "--max-args", "--max-procs", "--delimiter"}
    _check_argv(_after_options(argv[1:], with_value), depth + 1)


def _runner(argv: list[str], depth: int) -> None:
    """poetry run X / uv run X / npx X / pnpm exec X: se inspecciona X."""
    args = argv[1:]
    if args[:1] in (["run"], ["exec"]):
        _check_argv(_after_options(args[1:], set()), depth + 1)


def _docker(argv: list[str], depth: int) -> None:
    args = _after_options(argv[1:], {"-H", "--host", "--context", "-c", "--config"})
    if not args:
        return
    sub, rest = args[0], args[1:]
    if sub == "compose":
        _direct_compose(rest, depth)
    elif sub in {"rm", "rmi", "kill"}:
        raise Blocked(f"docker {sub} borra o mata contenedores")
    elif sub in {"system", "volume", "image", "container", "network", "builder"} and rest[:1] in (["prune"], ["rm"]):
        raise Blocked(f"docker {sub} {rest[0]} borra recursos")
    elif sub == "exec":
        _check_argv(_after_options(rest, {"-e", "--env", "-w", "--workdir", "-u", "--user"})[1:], depth + 1)


def _docker_compose(argv: list[str], depth: int) -> None:
    _direct_compose(argv[1:], depth)


def _direct_compose(args: list[str], depth: int) -> None:
    sub = _after_options(args, {"-f", "--file", "-p", "--project-name", "--env-file", "--profile"})[:1]
    if sub not in (["ls"], ["version"]) and _in_slotted_worktree():
        raise Blocked(
            "este worktree tiene stack propio: usa `lane stack <args>`; docker compose directo "
            "apunta al proyecto compartido y pisaria otros carriles"
        )
    _compose(args, depth)


def _compose(args: list[str], depth: int) -> None:
    args = _after_options(args, {"-f", "--file", "-p", "--project-name", "--env-file", "--profile"})
    if not args:
        return
    sub, rest = args[0], args[1:]
    if sub in {"down", "rm", "kill"}:
        raise Blocked(f"docker compose {sub} para o borra servicios")
    if sub in {"exec", "run"}:
        _check_argv(_after_options(rest, {"-e", "--env", "-w", "--workdir", "-u", "--user"})[1:], depth + 1)


def _in_slotted_worktree() -> bool:
    here = Path(_CWD.get() or os.getcwd()).resolve()
    for d in (here, *here.parents):
        if (d / ".lane" / "slot.env").is_file():
            return True
        if (d / ".git").exists():
            return False
    return False


def _stack(argv: list[str], depth: int) -> None:
    if argv[1:2] in (["assign"], ["info"], ["release"], ["wait"]):
        return
    _compose(argv[1:], depth)


def _lane(argv: list[str], depth: int) -> None:
    # El mate (ventana abierta por `lane mate`, que exporta LANE_ROLE=mate al proceso del agente)
    # lleva los carriles; un agente de carril no. La variable se lee del entorno del hook, no del
    # comando, asi que `LANE_ROLE=mate lane new` desde un carril no la falsifica.
    mate = os.environ.get("LANE_ROLE") == "mate"
    sub = argv[1:2]
    if sub == ["done"] and "--force" in argv:
        raise Blocked("lane done --force tira cambios o commits sin publicar; lo decide el operador")
    if sub in (["new"], ["done"], ["attach"], ["tell"], ["mate"]) and not mate:
        raise Blocked(f"lane {sub[0]} lleva carriles o agentes (gasta creditos); lo hace el mate o el operador")
    if sub == ["init"]:
        raise Blocked("lane init escribe la configuracion del repo; lo lanza el operador")
    if sub == ["stack"]:
        if argv[2:3] in (["on"], ["off"], ["release"]) and not mate:
            raise Blocked(f"lane stack {argv[2]} actua sobre stacks de otros carriles; lo hace el mate o el operador")
        _stack(["stack.sh", *argv[2:]], depth)
    # `lane ship` pasa: solo publica una rama que `lane ready` aprueba y nunca mergea.


# ── AWS ─────────────────────────────────────────────────────────────────────

AWS_READ_PREFIXES = ("describe-", "list-", "get-", "head-", "search-", "lookup-", "filter-", "batch-get-", "validate-")
AWS_READ_OPERATIONS = {"scan", "query", "wait", "help"}
AWS_EXTRA_READS = {"logs": {"tail", "start-query", "stop-query"}}
AWS_CLI_ONLY_READS = {"s3": {"ls"}, "configure": {"list", "get", "list-profiles"}, "sts": {"get-caller-identity"}}
AWS_SECRET_MARKERS = ("password", "token", "secret-value", "credentials", "authorization")
AWS_DECRYPT_SERVICES = {"ssm"}
AWS_GLOBAL_OPTIONS_WITH_VALUE = {
    "--profile", "--region", "--output", "--query", "--endpoint-url", "--color", "--ca-bundle",
    "--cli-read-timeout", "--cli-connect-timeout", "--cli-binary-format",
}


def check_aws_call(service: str, operation: str, *, decrypts: bool = False, positional: list[str] | None = None) -> None:
    mode = _AWS_MODE.get()
    if mode == "allow":
        return
    if mode != "readonly":
        raise Blocked("aws actua sobre recursos cloud (en .lane/lane.ini [guard] aws = deny)")
    service, operation = service.lower(), operation.lower()
    if service == "s3" and operation in {"cp", "sync"}:
        src, dst = (positional or [])[2:3], (positional or [])[3:4]
        if src and src[0].startswith("s3://") and dst and not dst[0].startswith("s3://"):
            return  # descarga a local: es una lectura
        raise Blocked(f"aws s3 {operation} solo se permite de s3:// a local (lectura)")
    if service in AWS_CLI_ONLY_READS and operation in AWS_CLI_ONLY_READS[service]:
        return
    if service in {"s3", "configure"}:
        raise Blocked(f"aws {service} {operation} no es una operacion de lectura permitida")
    if not operation or operation in AWS_EXTRA_READS.get(service, set()):
        return
    if any(marker in operation for marker in AWS_SECRET_MARKERS):
        raise Blocked(f"aws {service} {operation} expone secretos o credenciales")
    if decrypts and service in AWS_DECRYPT_SERVICES:
        raise Blocked(f"aws {service} {operation} con descifrado expone secretos")
    if operation in AWS_READ_OPERATIONS or operation.startswith(AWS_READ_PREFIXES):
        return
    raise Blocked(f"aws {service} {operation} no es de solo lectura")


def _aws(argv: list[str], depth: int) -> None:
    positional: list[str] = []
    args = argv[1:]
    i = 0
    while i < len(args):
        a = args[i]
        if a in AWS_GLOBAL_OPTIONS_WITH_VALUE:
            i += 2
            continue
        if not a.startswith("-"):
            positional.append(a)
        i += 1
    if not positional:
        return  # aws --version, aws help
    service = positional[0]
    operation = positional[1] if len(positional) > 1 else ""
    check_aws_call(service, operation, decrypts="--with-decryption" in args, positional=positional)


def check_use_aws(tool_input: dict) -> None:
    params = tool_input.get("parameters") or {}
    decrypts = any(re.sub(r"[-_]", "", str(k)).lower() == "withdecryption" and v for k, v in params.items())
    check_aws_call(str(tool_input.get("service_name", "")), str(tool_input.get("operation_name", "")), decrypts=decrypts)


RULES: dict[str, Callable[[list[str], int], None]] = {
    "git": _git,
    "rm": _rm,
    "eval": _eval,
    "find": _find,
    "xargs": _xargs,
    "poetry": _runner,
    "uv": _runner,
    "pnpm": _runner,
    "npx": lambda argv, depth: _check_argv(argv[1:], depth + 1),
    "docker": _docker,
    "docker-compose": _docker_compose,
    "stack.sh": _stack,
    "lane": _lane,
    "node": _node,
    "django-admin": lambda argv, depth: _manage_py(argv[1:]),
    "aws": _aws,
    **{s: _shell for s in SHELLS},
    **{c: _deny(f"{c} eleva privilegios") for c in ("sudo", "doas", "su", "pkexec")},
    **{c: _deny(f"{c} sobrescribe datos de forma irreversible") for c in ("dd", "shred", "wipefs", "truncate")},
    "pkill": _deny("pkill mata procesos por nombre, tambien los de otros carriles; mata tu PID concreto"),
    "killall": _deny("killall mata procesos por nombre, tambien los de otros carriles; mata tu PID concreto"),
}


# ── entrada ─────────────────────────────────────────────────────────────────


def project_rules(root: Path) -> tuple[str, list[tuple[re.Pattern[str], str]]]:
    cfg = lanecfg.load(root)
    aws = lanecfg.get(cfg, "guard.aws", "readonly") or "readonly"
    rules: list[tuple[re.Pattern[str], str]] = []
    if cfg.has_section("guard"):
        for key, value in cfg.items("guard"):
            if key.startswith("deny."):
                pattern, _, reason = value.partition("=>")
                rules.append((re.compile(pattern.strip()), reason.strip() or f"regla de proyecto {key}"))
    return aws, rules


def main(argv: list[str]) -> int:
    try:
        raw = sys.stdin.read()
        event = json.loads(raw) if raw.strip() else {}
        tool = str(event.get("tool_name", ""))
        tool_input = event.get("tool_input") or {}
        cwd = tool_input.get("working_dir") or event.get("cwd") or os.getcwd()
        root = lanecfg.repo_root(Path(cwd)) if Path(cwd).is_dir() else Path(__file__).resolve().parent.parent
        aws, rules = project_rules(root)
        if "--aws-readonly" in argv:
            aws = "readonly"
        if tool in SHELL_TOOLS:
            token = _CWD.set(cwd)
            try:
                check(str(tool_input.get("command", "")), aws=aws, project_rules=rules)
            finally:
                _CWD.reset(token)
        elif tool in AWS_TOOLS:
            token = _AWS_MODE.set(aws)
            try:
                check_use_aws(tool_input)
            finally:
                _AWS_MODE.reset(token)
        return 0
    except NotInspectable as exc:
        print(f"guard no puede leer el comando: {exc}. No esta prohibido: reescribelo. {exc.fix}", file=sys.stderr)
        return 2
    except Blocked as exc:
        print(
            f"guard bloqueo la llamada: {exc}. No busques otra sintaxis: si hace falta, pide al operador "
            "en la linea TE NECESITO.",
            file=sys.stderr,
        )
        return 2
    except Exception as exc:  # noqa: BLE001 - falla cerrado
        print(f"guard fallo y bloquea por seguridad: {exc!r}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
