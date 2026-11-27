# AGENTS.md — {{NAME}}

Instrucciones de este repo para cualquier agente. El protocolo comun (brief, verify, guard, cierre
de turno) es global y ya lo tienes cargado: aqui solo va lo de {{NAME}}. Corto y verdadero: si una
regla se puede comprobar con un script, no la escribas aqui, añade un paso a `.lane/verify.d/`.

## Que es

<!-- Una o dos frases: que hace el sistema y para quien. -->

## Como se trabaja aqui

- Lenguaje y gestor de paquetes:
- Verificar: `lane verify` (pasos: `lane verify --list`)
- Levantar la app: `lane stack up -d && lane stack wait`
- Donde vive cada cosa:

## Lo que no es obvio

<!-- Convenciones que no son mecanicas, trampas del entorno, decisiones ya tomadas. -->
