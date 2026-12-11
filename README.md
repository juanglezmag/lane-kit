# lane-kit

Hablas con un agente, el mate, y el lleva una tripulacion de agentes de codigo (Claude Code, Codex,
Kiro) en paralelo: cada tarea en su worktree, su ventana tmux y su agente. El mate escribe el brief,
lanza el carril, lo vigila sin gastar tokens, resuelve lo que puede, te sube solo las decisiones de
verdad y te devuelve PRs verificadas.

Principio: **el repo es la memoria, no el prompt.** Lo que tiene que cumplirse vive en codigo
(guard, verify, `lane ready`). Las instrucciones solo enseñan a usarlo.

## Instalar

```bash
git clone git@github.com:<tu-usuario>/lane-kit.git ~/lane-kit
~/lane-kit/install.sh --skills-from=~/.kiro/skills        # global; --only=claude,codex para limitar
lane doctor

cd ~/mi-proyecto
lane init --recipe python-lint,python-tests --prefix jgm --agent claude
lane verify
```

`install.sh` engancha el guard en Claude Code, Codex y Kiro, y carga el protocolo de carril
(`global/AGENTS.md`) en todos. `--skills-from` enlaza tus skills (pstack) a todos los CLIs desde una
sola fuente.

## Trabajo diario: el mate

```bash
lane mate          # abre (o vuelve a) la ventana del mate; desde ahi, solo hablas con el
```

```
> arregla el test flaky del login y añade modo oscuro
  (el mate escribe dos briefs, lanza dos carriles y arma `lane watch`)
  ...
  PR lista: https://github.com/tu/app/pull/42 (fix-login-flaky, trivial, verify verde a1b2c3d)
  Necesito una decision en dark-mode: ...
```

El rol del mate esta en `global/MATE.md`. Las piezas que usa:

| Comando | Que hace |
|---|---|
| `lane watch` | Duerme sin gastar tokens y sale con JSON cuando un carril te espera, cambia lo que pide o termina. El mate lo lanza en segundo plano y le despierta al salir. Lo ya entregado no se repite. |
| `lane peek <slug>` | Ultimas lineas del panel de un carril. |
| `lane tell <slug> "..."` | Escribe en el panel del carril y pulsa Enter: respuestas, "sigue", arreglos. |
| `lane new` / `ready` / `ship` / `done` | El ciclo del carril (abajo). |

El guard solo deja `lane new`, `done`, `attach`, `tell` y `stack on/off` a la ventana del mate
(`LANE_ROLE=mate`, que pone `lane mate`). Un agente de carril no puede lanzar ni cerrar carriles.
`lane done --force` solo lo lanza el operador.

## El carril

```bash
lane new feat paginacion --brief-file b.md [--agent codex] [--stack]   # brief: OBJETIVO / CHECK / CLASE / ZONA
lane inbox [--all]          # prefijo+i en tmux: lo que espera; prefijo+b: volver
lane ready paginacion       # verify verde EN HEAD, runtime si toca, base integrada
lane ship paginacion        # si ready pasa: push y pr_command. Nunca mergea
lane done paginacion        # cierra el panel, baja el stack, quita el worktree (si esta publicado)
```

`lane` sabe el estado de cada carril por lo que se ve en su panel de tmux y por el bloque de cierre
`ESTADO / TE NECESITO / EVIDENCIA`. No lee transcripts, asi que vale para cualquier CLI.

## Personalizar un proyecto

Todo esta en `.lane/lane.ini` y `.lane/verify.d/`:

- **Verificacion**: un fichero por paso en `.lane/verify.d/`, en orden. `lane recipes` lista los de
  partida. Cabecera `# lane:tags=a,b` para `--tags`/`--skip-slow`. Exit 3 = OMITIDO.
- **Runtime**: `[verify] runtime_paths` son los globs del camino de ejecucion real. Un cambio que
  los toque no pasa `lane ready` sin un paso `runtime` ejecutado en verde.
- **Carriles**: `[lanes] max_live` (tope de carriles vivos) y `spawn_agent` (agente de los carriles
  que abre el mate). `[mate] agent` elige el agente del mate.
- **Guard**: `[guard] aws = deny|readonly|allow` y `deny.N = <regex> => <motivo>`.
- **Stack**: `[stack]` compose, puertos por slot, URLs de `wait`, `build_paths` para `fresh`.
- **Instrucciones**: `AGENTS.md` del repo, solo lo que no es mecanico.

## El guard

`core/guard.py`, el mismo para los tres CLIs (Claude Code y Codex mandan `Bash`, Kiro `shell`,
`execute_bash` o `use_aws`). Bloquea push, reset --hard, clean, amend, rebase, branch -D,
`checkout .`, rm -r, docker down/rm/prune/kill, sudo, dd, `worktree remove`, comandos que no puede
leer y escrituras o secretos en AWS. Deja pasar `lane ship`, que solo publica lo que `lane ready`
aprueba. No trata como comandos el contenido de un heredoc que escribe un fichero, pero si
inspecciona `bash <<EOF`, `python - <<EOF` y `$(...)` en heredocs sin comillas.

## Estructura

```
bin/lane            CLI
core/               guard, verify, stack, check_harness, setup
global/             protocolo de carril (AGENTS.md), rol del mate (MATE.md), agente de Kiro
project/            lo que escribe `lane init`
recipes/verify/     pasos de verify de partida
tests/              unittest, sin dependencias
```

## Desarrollo

```bash
python3 -m unittest discover -s tests     # guard con comandos reales, install, init, verify, ready/ship
                                          # y el ciclo del mate en tmux (new, watch, tell, peek, ship, done)
```

Requisitos: Python ≥ 3.10 (solo stdlib), git ≥ 2.38, tmux ≥ 3.2, docker compose v2 si usas `[stack]`.

El mate necesita un CLI con comandos en segundo plano que lo despierten al terminar (Claude Code).
Sin probar con los CLIs reales: `--add-dir` de Codex para commitear desde un worktree, y que Codex
confie en el hook (`/hooks`).
