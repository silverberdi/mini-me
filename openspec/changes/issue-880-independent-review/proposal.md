# Proposal

## Why

Las revisiones independientes pueden redespacharse después de un timeout, reinicio o pérdida de persistencia aunque la invocación externa ya haya sido aceptada, y el sistema no conserva suficiente evidencia para distinguir consumo real, reservas y contexto repetido. Esto puede multiplicar coste y latencia sin demostrar una mejora equivalente, especialmente en rondas correctivas y diffs particionados.

## What Changes

- Establecer una identidad durable por solicitud de revisión que incluya run, etapa, candidato/base, generación, ronda, partición e intento, y reconciliar esa identidad antes de permitir un nuevo despacho.
- Registrar telemetría segura y agnóstica al modelo, proveedor y ejecutor: tamaños y hashes por categoría de contexto, solicitudes, correlaciones, duración, uso observado y coste liquidado cuando existan.
- Separar explícitamente tamaño local, estimación conservadora, reserva, consumo observado, coste derivado y liquidación; impedir que una estimación se presente como consumo real.
- Evitar reenvíos íntegros demostrablemente innecesarios en revisiones correctivas. Una nueva SHA corregida no invalida por sí sola la incrementalidad: exige relación verificable con la última revisión completa/válida, misma base, alcance, reglas, especificación, manifest de cobertura y delta íntegro; cualquier faltante fuerza revisión completa.
- Mantener cobertura verificable del diff, independencia del revisor, aislamiento read-only, FIFO, claims, fencing y políticas existentes de proveedores.
- Añadir pruebas focalizadas con PostgreSQL real y adaptadores deterministas para duplicación, recuperación ambigua, liquidación idempotente, contexto incremental y compatibilidad de registros históricos.

## Capabilities

### New Capabilities

Ninguna. El cambio modifica contratos de capacidades existentes.

### Modified Capabilities

- `durable-sequential-dispatch`: una revisión externa ambigua debe reconciliarse antes de reintentarse, con identidad estable por solicitud y sin doble despacho.
- `durable-cost-settlement`: reservas, uso observado y liquidación deben permanecer separados y ser idempotentes, con telemetría segura.
- `incremental-project-context`: las revisiones correctivas deben transportar solo el contexto suficiente verificable, sin perder cobertura ni independencia.

## Impact

Afecta la coordinación de `PROPOSAL_REVIEW` y `CODE_REVIEW`, el despacho de Codex y Antigravity nativos, el adaptador OpenCode y todas sus rutas de proveedor, la persistencia de intentos/telemetría/ledger, los adaptadores de recuperación y las pruebas de integración. Puede requerir una migración compatible para nuevas columnas o tablas, pero no debe cambiar presupuestos, proveedores autorizados, tamaño del pool, perfiles, FIFO ni despliegue productivo. Las pruebas deben distinguir evidencia real disponible de faltantes históricos y no presentar adaptadores deterministas como consumo real del proveedor.
