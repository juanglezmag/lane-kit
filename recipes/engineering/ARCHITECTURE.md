# ARCHITECTURE — {{NAME}}

Mapa para decidir **donde** vive un cambio. El agente lo lee en la fase de arqueologia y nombra
el modulo, puerto o fichero antes de editar. Mantenlo corto y verdadero: si miente, el agente
pone el codigo en el sitio equivocado con total confianza.

## Capas

<!-- Ejemplo hexagonal. Si cambias las capas, cambia tambien [arch] en .lane/lane.ini. -->
| Capa | Carpeta | Puede importar |
|---|---|---|
| domain | `src/domain/` | stdlib, pydantic |
| application | `src/application/` | domain |
| infrastructure | `src/infrastructure/` | todo |

## Puertos y adapters

| Puerto (interfaz) | Adapter(s) | Wiring |
|---|---|---|
| | | |

## Flujos principales (call graph)

<!-- request -> vista -> caso de uso -> puerto -> adapter; workers; colas. -->
