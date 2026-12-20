#!/usr/bin/env python3
"""Capa de multiplexor de lane: donde viven los paneles de los agentes (solo stdlib, Python >= 3.10).

`bin/lane` no llama a tmux directamente: pide un `Mux` con `get(backend)` y usa su interfaz.
Un "target" es opaco para lane: lo devuelve `find_pane`/`find_window` y se lo devuelve al mux.

Backends:
  tmux  adaptador de primera clase (comportamiento historico de lane).
  rex   pendiente: sus flags no se codifican hasta verificarlos con `rex --help`.
  auto  $REX_BLOCK -> rex; si no tmux ($TMUX o no).
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

from lanecfg import MUX_BACKENDS as BACKENDS  # una sola fuente


class Mux:
    """Lo que lane necesita de un multiplexor."""

    name = "?"

    def available(self) -> bool:
        raise NotImplementedError

    def inside(self) -> bool:
        """¿Estamos ya dentro de una sesion de este multiplexor?"""
        raise NotImplementedError

    def launch(self, session: str, window: str, cwd: Path, shell_cmd: str) -> str:
        """Abre una ventana `window` en `cwd` que ejecuta `bash -lc shell_cmd`. Devuelve la sesion usada."""
        raise NotImplementedError

    def configure(self, lane_bin: str) -> None:
        """Integraciones de UI (barra de estado, atajos). Idempotente."""

    def find_pane(self, path: Path) -> tuple[str, str] | None:
        """(target, comando en primer plano) del panel abierto en `path` o debajo."""
        raise NotImplementedError

    def find_window(self, name: str, cwd: Path) -> str | None:
        """Target de la ventana llamada `name` abierta en exactamente `cwd`."""
        raise NotImplementedError

    def capture(self, target: str, lines: int) -> str:
        raise NotImplementedError

    def send_text(self, target: str, text: str) -> None:
        """Escribe `text` literal (sin Enter)."""
        raise NotImplementedError

    def send_enter(self, target: str) -> None:
        raise NotImplementedError

    def kill(self, target: str) -> None:
        raise NotImplementedError

    def focus(self, target: str) -> int:
        """Lleva al usuario al panel. Fuera del multiplexor puede reemplazar el proceso (attach)."""
        raise NotImplementedError

    def back(self) -> int:
        """Vuelve al panel desde el que se hizo el ultimo `focus`."""
        raise NotImplementedError

    def notify(self, msg: str) -> None:
        """Mensaje breve en la UI del multiplexor, si la tiene."""


class TmuxMux(Mux):
    name = "tmux"

    @staticmethod
    def run(*args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(["tmux", *args], capture_output=True, text=True)

    def available(self) -> bool:
        return shutil.which("tmux") is not None

    def inside(self) -> bool:
        return bool(os.environ.get("TMUX"))

    def launch(self, session: str, window: str, cwd: Path, shell_cmd: str) -> str:
        current = self.run("display-message", "-p", "#S").stdout.strip() if self.inside() else ""
        target_session = current or session
        if current or self.run("has-session", "-t", session).returncode == 0:
            self.run("new-window", "-d", "-t", f"{target_session}:", "-n", window, "-c", str(cwd), "bash", "-lc", shell_cmd)
        else:
            self.run("new-session", "-d", "-s", session, "-n", window, "-c", str(cwd), "bash", "-lc", shell_cmd)
            target_session = session
        return target_session

    def configure(self, lane_bin: str) -> None:
        segment = f"#({lane_bin} status --tmux) "
        current = self.run("show-options", "-gv", "status-right").stdout.rstrip("\n")
        if segment not in current:
            self.run("set-option", "-g", "status-right", segment + current)
        self.run("set-option", "-g", "status-right-length", "160")
        self.run("set-option", "-g", "status-interval", "10")
        self.run("bind-key", "i", "display-popup", "-E", "-w", "90%", "-h", "60%", f"{lane_bin} pick")
        self.run("bind-key", "b", "run-shell", f"{lane_bin} back")

    def find_pane(self, path: Path) -> tuple[str, str] | None:
        listing = self.run("list-panes", "-a", "-F",
                           "#{session_name}:#{window_index}.#{pane_index}\t#{pane_current_path}\t#{pane_current_command}")
        p = str(path)
        for line in listing.stdout.splitlines():
            target, cwd, command = (line.split("\t") + ["", ""])[:3]
            if cwd == p or cwd.startswith(p + "/"):
                return target, command
        return None

    def find_window(self, name: str, cwd: Path) -> str | None:
        panes = self.run("list-panes", "-a", "-F", "#{session_name}:#{window_index}\t#{window_name}\t#{pane_current_path}").stdout
        for line in panes.splitlines():
            target, wname, wcwd = (line.split("\t") + ["", ""])[:3]
            if wname == name and wcwd == str(cwd):
                return target
        return None

    def capture(self, target: str, lines: int) -> str:
        return self.run("capture-pane", "-p", "-t", target, "-S", f"-{lines}").stdout

    def send_text(self, target: str, text: str) -> None:
        self.run("send-keys", "-t", target, "-l", text)

    def send_enter(self, target: str) -> None:
        self.run("send-keys", "-t", target, "Enter")

    def kill(self, target: str) -> None:
        self.run("kill-pane", "-t", target)

    def focus(self, target: str) -> int:
        # Dos formas de target: panel "s:w.p" (find_pane, lane go) o ventana "s:w" (find_window, lane mate).
        # tmux no admite '.' ni ':' en nombres de sesion, asi que el '.' tras ':' identifica un panel.
        if "." not in target.split(":", 1)[-1]:
            if self.inside():
                self.run("switch-client", "-t", target)
            elif os.isatty(1):
                os.execvp("tmux", ["tmux", "attach", "-t", target])
            return 0
        session, window = target.split(":", 1)[0], target.rsplit(".", 1)[0]
        if self.inside():
            here = self.run("display-message", "-p", "#{session_name}:#{window_index}.#{pane_index}").stdout.strip()
            if here and here != target:
                self.run("set-option", "-g", "@lane_back", here)
            self.run("select-window", "-t", window)
            self.run("select-pane", "-t", target)
            self.run("switch-client", "-t", session)
            return 0
        self.run("select-window", "-t", window)
        os.execvp("tmux", ["tmux", "attach", "-t", session])
        return 0

    def back(self) -> int:
        target = self.run("show-options", "-gqv", "@lane_back").stdout.strip()
        if not target:
            self.notify("lane: no hay panel al que volver")
            return 1
        self.run("switch-client", "-t", target.split(":", 1)[0])
        self.run("select-window", "-t", target.rsplit(".", 1)[0])
        self.run("select-pane", "-t", target)
        return 0

    def notify(self, msg: str) -> None:
        self.run("display-message", msg)


class RexMux(Mux):
    """Pendiente. No se codifican flags de Rex sin verificarlos antes con `rex --help`."""

    name = "rex"

    def available(self) -> bool:
        return shutil.which("rex") is not None

    def inside(self) -> bool:
        return bool(os.environ.get("REX_BLOCK"))

    def _pending(self, *_: object, **__: object):
        raise SystemExit("error: el backend rex aun no esta implementado (flags sin verificar con `rex --help`). "
                         "Usa [mux] backend = tmux en .lane/lane.ini.")

    launch = find_pane = find_window = capture = send_text = send_enter = kill = focus = back = _pending  # type: ignore[assignment]


def resolve(backend: str, env: dict[str, str] | None = None) -> str:
    """Nombre del backend efectivo. `auto`: $REX_BLOCK -> rex, $TMUX -> tmux, si no tmux."""
    env = os.environ if env is None else env
    backend = (backend or "auto").strip().lower()
    if backend not in BACKENDS:
        raise SystemExit(f"error: [mux] backend = {backend} no vale ({' | '.join(BACKENDS)})")
    if backend != "auto":
        return backend
    if env.get("REX_BLOCK"):
        return "rex"
    return "tmux"


def get(backend: str = "auto", env: dict[str, str] | None = None) -> Mux:
    return {"tmux": TmuxMux, "rex": RexMux}[resolve(backend, env)]()
