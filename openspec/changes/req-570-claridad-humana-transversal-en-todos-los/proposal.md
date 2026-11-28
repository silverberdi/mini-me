# Proposal

## Why

Los gates humanos de mini me todavía pueden mezclar mensajes funcionales con códigos internos, tareas abreviadas, hashes y opciones cuyo efecto real no queda claro. Esto obliga al operador a interpretar detalles de implementación para decidir sobre aclaraciones, factibilidad, recuperación, revisión o presupuesto, aumentando el riesgo de una decisión informada de forma incompleta. El Change establece un estándar transversal de español claro y contexto verificable para que cada gate explique qué ocurrió, qué está pendiente o afectado y qué consecuencia tiene cada opción.

## What Changes

- Unificar la construcción de `human_payload` para todos los gates de operador alcanzados por la coordinación, factibilidad, recuperación de Apply y revisión.
- Redactar el resumen funcional en español claro, incluyendo el contexto de la etapa y la situación que requiere atención humana.
- Desglosar `affected_items` y `pending_items` con el identificador acompañado de su título o texto completo, y con enlace o extracto navegable cuando proceda desde `tasks.md`, `spec.md` u otro artefacto del Change.
- Describir cada opción con su acción concreta, lo que aplicará o descartará y el estado que quedará persistido, manteniendo separados los valores originales que necesita la autoridad de respuesta.
- Retirar salidas legadas crudas o ambiguas de los tipos de gate cubiertos, conservando el comportamiento fail-closed, la identidad del gate y la evidencia técnica para auditoría.
- Añadir cobertura enfocada de backend, frontend y navegador real para comprobar la claridad transversal y la preservación del camino autorizado de respuesta.

## Capabilities

### New Capabilities

<!-- None. The change extends existing gate and operator-observability contracts. -->

### Modified Capabilities

- `pwa-runs-and-pipeline-observability`: exigir que todo gate expuesto al operador presente contexto funcional, elementos pendientes o afectados descritos completamente y opciones con consecuencias comprensibles, sin identificadores técnicos aislados.
- `openspec-native-propose`: ampliar la claridad del gate de aclaración, factibilidad y revisión de propuesta para tareas, bloqueos, evidencias y acciones de actualización, sin cambiar la autoridad del workflow nativo.
- `openspec-native-apply-and-verify`: ampliar la claridad de los gates de escalamiento, recuperación y verificación para explicar tareas afectadas, evidencia disponible, acciones aplicables y estado resultante.
- `structured-review-verdict`: exigir que hallazgos y decisiones de revisión que alimenten un gate mantengan redacción clara en español y contexto suficiente para comprender ubicación, incumplimiento, corrección y consecuencia.

## Impact

- Afecta la capa común de construcción de payloads y sus consumidores en `OrchestrationCoordinator`, `ProposalFeasibilityService`, `ApplyCheckpointRecovery` y módulos de revisión.
- Afecta los contratos de lectura de Runs y la presentación de gates en Dashboard/Trabajo actual, incluida la navegación a artefactos o extractos del Change.
- Afecta pruebas unitarias, de integración y de navegador del flujo de gates; el chequeo Playwright debe observar la interfaz servida y el endpoint de respuesta existente.
- No cambia los valores originales de las opciones, las transiciones autorizadas, la persistencia mínima PostgreSQL, la autoridad de OpenSpec ni introduce nuevos estados, proveedores o workflows.
