# CONTRACT — {{NAME}}

Principios que el trabajo de cualquier agente (y persona) tiene que respetar. Cada uno lleva su
nivel de verificabilidad y **lo que lo hace cumplir**. Un principio de nivel A sin control
mecanico es un principio de nivel B que se ha puesto una etiqueta falsa.

- **A** mecanico: lo hace cumplir un script de `.lane/verify.d/` o el guard. Falla en CI.
- **B** revision: lo comprueba `/review-pr` con una lente concreta.
- **C** decision humana: lo decide el operador; el agente lo escala.

| ID | Principio | Nivel | Lo hace cumplir |
|---|---|---|---|
| EC-01 | Las dependencias apuntan hacia dentro (capas) | A | `lane arch` (paso arch de verify) |
| EC-02 | Lo externo (BD, LLM, APIs) entra por un puerto y un adapter | B | lente de arquitectura |
| EC-03 | Toda entrada externa se valida en el borde | B | lente de API |
| EC-04 | Cada cambio trae tests de comportamiento | A/B | gate de cobertura (20-tests) + lente de tests |
| EC-05 | Lo irreversible lo decide una persona | A | guard global en los tres CLIs (`lane doctor`, paso 90-harness) |
| EC-06 | La verificacion es reproducible y unica | A | `lane verify` = CI; sello en HEAD (`lane ready`) |
| EC-07 | Toda excepcion se registra antes del merge | B | `engineering/EXCEPTIONS.md` |
| EC-08 | Primero lo minimo que funciona; luego mejorar | B | revision |

Al instalar el kit en un proyecto, reescribe esta tabla con los principios reales del proyecto y
mueve a nivel A todo lo que se pueda convertir en un paso de verify.
