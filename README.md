# lane-kit

Base global para trabajar con agentes de código (Claude Code, Codex, Kiro) en paralelo y con
confianza, que luego personalizas por proyecto. Un núcleo pequeño que se instala una vez por
máquina y una carpeta `.lane/` por repo con lo específico.

Principio: **el repo es la memoria técnica, no el prompt.** Lo que tiene que sobrevivir a un
cambio de modelo o de CLI vive en código (guard, verify, checks). Las instrucciones solo enseñan a
usarlo. Primero confianza en un agente (verifica y demuestra su trabajo), después paralelismo.

## Dos capas

| Capa | Dónde | Qué |
|---|---|---|
| **Global** (una vez por máquina) | `~/.lane` → este repo | `lane`, el guard en los tres CLIs, el protocolo de trabajo (`global/AGENTS.md`), verify, stack, evals |
| **Proyecto** (una vez por repo) | `.lane/`, `AGENTS.md` | base y ramas, agentes, pasos de verify, rutas de runtime, nivel de autonomía, reglas extra del guard, stack, capas |

Sin `lane init`, un repo ya tiene el guard y el protocolo global. `lane init` añade carriles,
verify y lo demás.

## Instalar

```bash
git clone git@github.com:<tu-usuario>/lane-kit.git ~/lane-kit
~/lane-kit/install.sh --skills-from=~/.kiro/skills        # global; --only=claude,codex para limitar
lane doctor

cd ~/mi-proyecto
lane init --recipe python-lint,python-tests,arch --prefix jgm --agent claude   # --personal: fuera de git
lane verify
```

`install.sh` engancha el guard en `~/.claude/settings.json`, `~/.codex/hooks.json` y un agente
`lane` de Kiro. `~/.claude/CLAUDE.md` importa `global/AGENTS.md` y `~/.codex/AGENTS.md` recibe una
copia generada (Codex no importa ficheros). `--skills-from` enlaza tus skills (pstack) a todos los
CLIs desde una sola fuente.

## Personalizar un proyecto

Todo lo específico está en `.lane/lane.ini` y `.lane/verify.d/`:

- **Verificación**: un fichero por paso en `.lane/verify.d/`, en orden. `lane recipes` lista los de
  partida (python-lint, python-tests, arch, node, runtime-compose). Cabecera `# lane:tags=a,b` para
  `--tags`/`--skip-slow`. Exit 3 = OMITIDO.
- **Runtime**: `[verify] runtime_paths` son los globs del camino de ejecución real. Un cambio que
  los toque no pasa `lane ready` sin un paso `runtime` ejecutado en verde, sea cual sea su clase.
- **Autonomía**: `[autonomy]` nivel por clase (ver abajo).
- **Guard**: `[guard] aws = deny|readonly|allow` y `deny.N = <regex> => <motivo>`.
- **Stack**: `[stack]` compose, puertos por slot, URLs de `wait`, `build_paths` para `fresh`.
- **Capas**: `[arch]` capas y qué puede importar cada una; `lane arch --init-baseline` en legacy.
- **Instrucciones**: `AGENTS.md` del repo, solo lo que no es mecánico.

## Trabajo diario

```bash
lane brief > b.md && $EDITOR b.md     # OBJETIVO / CHECK (que pase o falle) / CLASE / ZONA
lane new feat paginacion --brief-file b.md [--agent codex] [--stack]
lane inbox                            # prefijo+i en tmux: lo que te espera; prefijo+b: volver
lane ready paginacion                 # verify verde EN HEAD, runtime si toca, base integrada
lane ship paginacion                  # (o el agente) publica lo que permita el nivel de su clase
lane done paginacion
```

`lane` sabe el estado de cada carril por lo que se ve en su panel de tmux y por el bloque de
cierre `ESTADO / TE NECESITO / EVIDENCIA`. No lee transcripts, así que vale para cualquier CLI.

## Cómo se gana la confianza

| Mecanismo | Comando | Qué resuelve |
|---|---|---|
| Autonomía por clase e historial | `lane autonomy`, `lane ship`, `lane revert` | La bandeja no es el cuello de botella para siempre. Niveles 0–3: push+PR → merge a `lane/integration` (con verify sobre el resultado del merge y review sin hallazgos high) → merge a base (solo trivial). Propone subir con una racha de N carriles listos al primer intento y bajar con un revert. |
| Ceremonia medida | `lane autonomy` (columna ceremonia) | Qué parte de los `TE NECESITO` son decisiones de verdad y qué parte "¿sigo?" o cierres sin bloque. |
| Runtime por lo que se toca | `[verify] runtime_paths` + `lane ready` | La prueba de runtime la exige el código tocado, no la clase de riesgo. |
| Capas mecánicas | `lane arch` | La regla de dependencias pasa de prompt a check, con baseline que solo encoge. |
| Revisión ≠ verificación | `lane lens-stats` | Qué lentes de review acaban cambiando código y cuáles se refutan; los revisores escriben `.lane/reviews/<sha>.json`. |
| Evals desde el ledger | `lane eval`, `lane eval --new AE-001` | Cada error reproducible es un caso (`brief.md` + `check.sh`) que se repite contra cada CLI o modelo. |
| Una sola fuente | `lane doctor`, `lane sync` | Detecta un CLI sin guard, instrucciones generadas que divergen de la fuente y skills con varias versiones. |

## El guard

`core/guard.py`, el mismo para los tres CLIs (Claude Code y Codex mandan `Bash`, Kiro `shell`,
`execute_bash` o `use_aws`). Bloquea push, reset --hard, clean, amend, rebase, branch -D,
`checkout .`, rm -r, docker down/rm/prune/kill, sudo, dd, `worktree remove`, comandos que no puede
leer y escrituras o secretos en AWS. Deja pasar `lane ship`, que hace sus propias comprobaciones.
No trata como comandos el contenido de un heredoc que escribe un fichero, pero sí inspecciona
`bash <<EOF`, `python - <<EOF` y `$(...)` en heredocs sin comillas.

## Estructura

```
bin/lane            CLI
core/               guard, verify, stack, arch_check, check_harness, check_ledger, lens_stats, evals, setup
global/             protocolo global (AGENTS.md) y agente de Kiro
project/            lo que escribe `lane init`
recipes/verify/     pasos de verify de partida
recipes/engineering/ CONTRACT, ARCHITECTURE, WORKFLOW, EXCEPTIONS, LEDGER (lane init --engineering)
tests/              unittest, sin dependencias
```

## Desarrollo

```bash
python3 -m unittest discover -s tests     # 37 tests: guard con comandos reales, install, init, verify,
                                          # ready/ship/autonomy, lens-stats, eval y un ciclo en tmux
```

Requisitos: Python ≥ 3.10 (solo stdlib), git ≥ 2.38, tmux ≥ 3.2, docker compose v2 si usas `[stack]`.

Pendiente o sin probar con los CLIs reales: los flags headless de cada CLI en `[agents_headless]`,
`--add-dir` de Codex para commitear desde un worktree, y que Codex confíe en el hook (`/hooks`).
