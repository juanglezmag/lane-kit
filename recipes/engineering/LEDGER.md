# LEDGER — errores de agentes y su control

Cuando un agente se equivoca, el error se registra aqui y se convierte en un control, por este
orden de preferencia: arquitectura > tipo > lint > test > documentacion. Un error cuenta como
clase cuando ha pasado dos veces.

El paso `90-harness` de `lane verify` falla si una entrada no tiene los campos, o si una
"aplicado" no nombra un control que exista. Asi "aplicado" no puede significar "lo puse en un
prompt". Cada entrada aplicada es ademas un caso de eval: cuando cambies de modelo o de CLI,
repite su **Hecho** y comprueba que el control lo para.

Formato:

```
### AE-001 — titulo corto
- **Fecha / rama:** 2026-01-01 · feat/x
- **Hecho:** que hizo el agente y como se vio
- **Impacto:** tiempo o confianza perdida
- **Regla:** lo que no debe repetirse, en una frase
- **Control:** `ruta/al/test.py::test_nombre` o `.lane/verify.d/30-arch.sh` (o "—" si aun no hay)
- **Estado:** abierto | aplicado | descartado
```

<!-- Entradas a partir de aqui -->
