# Protocolo de trabajo (lane) — global, vale para cualquier repo

Estas instrucciones son las mismas en todos los proyectos y en todos los CLIs (Claude Code, Codex,
Kiro). Lo especifico de cada repo esta en su `AGENTS.md` y en `.lane/`. Si el repo y esto
discrepan, manda el repo. Las reglas que importan no dependen de que leas esto: las hacen cumplir
el guard (antes de cada comando) y `lane verify` / `lane ready` (antes de publicar).

## Antes de tocar codigo

1. Si existe `.lane/brief.md`, es tu tarea: OBJETIVO, CHECK, CLASE (trivial / medio / alto), ZONA.
   Si la CLASE te parece baja para lo que toca, dilo y trabaja con la mas alta.
2. Nombra donde vive el cambio (modulo, interfaz, fichero) segun la documentacion del repo. Si no
   puedes nombrarlo, lee mas antes de editar.
3. Trabajas en la rama y el worktree que ya existen. No crees ni borres ramas ni worktrees.

## Durante

- Unidades pequeñas y verificables, un commit por unidad (conventional commits). Nunca `--amend`,
  `rebase` ni `push` directo.
- Scripts de varias lineas: crea el fichero con tu herramienta de escritura y ejecutalo. No uses
  heredocs ni variables para construir comandos: el guard no aprueba lo que no puede leer.
- Stack: solo `lane stack <args>` (up, wait, logs, ps, exec, fresh). Antes de citar evidencia de
  runtime, `lane stack fresh`: una imagen anterior a tu codigo no prueba nada.

## Verificar es el criterio de parada

- `lane verify` completo y verde **sobre tu ultimo commit**, citando su ultima linea. `lane verify
  --skip-slow` para iterar; la pasada final es completa. El sello `.lane/verify.json` lleva el sha.
- Si tu cambio toca el camino de ejecucion real (requests, workers, colas, UI), demuestra el
  comportamiento con la app levantada: `lane ready` rechaza un cambio en `[verify] runtime_paths`
  sin un paso de runtime ejecutado, sea cual sea la clase.
- El mismo check falla 3 veces por la misma causa: para y reporta la causa raiz. No parchees.

## El guard

Bloquea lo irreversible (push, reset --hard, clean, amend, rebase, borrados recursivos, docker
down/prune, sudo, escrituras en la nube y las reglas del proyecto). Cuando bloquea, no busques otra
sintaxis: es una decision del operador y va en `TE NECESITO`. Si dice que no puede leer el
comando, no esta prohibido: reescribelo como indica.

## Publicar

`lane ship` es el unico camino para que publiques: comprueba lo mismo que `lane ready` (verify en
HEAD, runtime si toca, base integrada), hace push y abre la PR. Nunca mergea. Si dice que no, no lo
intentes por otra via.

## Escalar

Para y pide decision antes de actuar si el cambio toca auth o permisos, datos de usuarios,
concurrencia, migraciones o una interfaz compartida. Todo lo reversible: hazlo sin preguntar.
No termines un turno para preguntar "¿continuo?" sobre trabajo que cabe en el brief.

## Cierre de cada turno

Termina un turno solo si esta hecho y verificado, si necesitas una decision de la lista anterior,
o tras 3 fallos. Cierra SIEMPRE con este bloque, al final y sin nada detras. Es lo que lee quien te
lleva (el mate o el operador) sin abrir tu panel:

```
ESTADO       hecho | bloqueado | necesito decision
TE NECESITO  <la decision concreta y tu recomendacion; o "nada">
EVIDENCIA    verify: verde <sha> | rojo <paso> | no ejecutado · runtime: <lo observado | n/a>
```

## Si revisas una rama

Ejecuta primero `lane verify` y cita la salida: la evidencia ejecutada pesa mas que la opinion. Un
hallazgo grave necesita un escenario concreto de fallo; si al construirlo no se sostiene, descartalo.

## Cuando te equivocas

Si te corrigen algo que ya habia pasado, propon el control que lo impide la proxima vez, del mayor
nivel posible: arquitectura > tipo > lint > test (un paso en `.lane/verify.d/`) > regla del guard > doc.
