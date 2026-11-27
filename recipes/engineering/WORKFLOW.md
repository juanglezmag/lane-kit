# WORKFLOW — {{NAME}}

## Flujo de un carril

1. **Brief** (`lane brief`): OBJETIVO, CHECK, CLASE, ZONA. `lane new` no arranca sin OBJETIVO y
   CHECK, ni con una CLASE inventada. Si no sabes escribir el CHECK, la tarea no esta lista:
   pasala por `/sharpen`.
2. **Aislamiento**: `lane new <tipo> <slug>` crea el worktree y la rama desde la base y arranca el
   agente con el brief. El agente no crea ramas ni worktrees.
3. **Arqueologia**: antes de editar, el agente nombra donde vive el cambio (`ARCHITECTURE.md`).
4. **Implementacion** por unidades verificables, un commit por unidad.
5. **Verificacion**: `lane verify` completo y verde en el ultimo commit. Si cruza runtime,
   prueba con el stack del carril.
6. **Revision**: `/review-pr` (o el agente `reviewer`) sobre la rama.
7. **Cierre**: `lane ready <slug>` comprueba sello, arbol limpio y base integrada. Publicar y
   mergear lo decide el operador. `lane done <slug>` limpia.

## Escalado por riesgo, no por tamaño

| Clase | Ejemplos | Antes de codigo | Verificacion | Merge |
|---|---|---|---|---|
| trivial | texto, estilos, un test, config local | — | `verify.sh` | revision ligera |
| medio | feature o fix dentro de un modulo | arqueologia | `verify.sh` + runtime si cruza el request path | revision normal |
| alto | auth, datos, concurrencia, migraciones, interfaz compartida | `/architect` + `/interrogate` | `verify.sh` + runtime obligatorio (`lane ready` lo exige) | aprobacion humana explicita |

## Escalera de confianza

La autonomia se gana por clase y con datos. `lane autonomy` muestra por clase la racha de carriles
listos al primer intento, los reverts (`lane revert <slug>`) y cuanto de la bandeja es ceremonia, y
propone subir o bajar. El nivel lo fijas tu en `[autonomy]` de `.lane/lane.ini`; `lane ship` lo
hace cumplir (es el unico camino de publicacion que el guard deja al agente).

| Nivel | `lane ship` hace | Requisitos |
|---|---|---|
| 0 | nada: publica el operador | — |
| 1 | push de la rama + `pr_command` | `lane ready` |
| 2 | + merge a `integration_branch`, con verify sobre el resultado del merge | + review del HEAD sin high sin refutar |
| 3 | + merge a base (solo trivial) | igual que 2 |

Topes fijos: alto nunca pasa de 1, medio de 2. Un revert en los ultimos `promote_after` carriles
propone bajar un nivel.
