# Proposal

## Why

El ciclo de factibilidad puede detener un candidato en `NEEDS_HUMAN` cuando la única acción ofrecida es confirmar el avance a Verify y el cambio observado en `tasks.md` solo refina una descripción ya completada. Esto convierte una observación descriptiva, sin decisión de diseño ni cambio material de alcance, en un gate afirmativo sintético que interrumpe la entrega autónoma; ahora debe distinguirse de una divergencia sustantiva para preservar los gates humanos legítimos.

## What Changes

- Clasificar las discrepancias observadas al reevaluar la factibilidad de un candidato IMPLEMENTING, distinguiendo refinamientos cosméticos o descriptivos de alteraciones arquitectónicas, contractuales o de alcance.
- Permitir la transición autónoma a `VERIFYING` cuando todas las tareas están completadas, la discrepancia es no sustantiva y la única opción sería un acuse de aprobación sin alternativa técnica divergente.
- Registrar esa discrepancia como observación o diagnóstico no bloqueante, conservando la evidencia necesaria para que Verify evalúe el código real.
- Mantener el gate `NEEDS_HUMAN` para cambios sustantivos de requerimientos, especificaciones críticas o alcance, mostrando la pregunta vigente y alternativas divergentes reales.
- Cubrir ambos caminos con pruebas unitarias enfocadas en `proposal_feasibility.py` y `orchestration_coordinator.py`, sin sustituir la verificación real del candidato por mocks como evidencia E2E.

## Capabilities

### New Capabilities

<!-- No se introduce una capacidad independiente; el comportamiento pertenece a capacidades existentes. -->

### Modified Capabilities

- `openspec-orchestration-continuity`: cambiar la evaluación de gates de factibilidad para que un refinamiento descriptivo sin alternativas técnicas no cree un gate afirmativo sintético y permita continuar a Verify, manteniendo evidencia y gates para divergencias sustantivas.
- `openspec-native-apply-and-verify`: precisar la frontera entre drift material que exige volver al ciclo nativo de propuesta y refinamiento descriptivo de tareas completadas que puede avanzar a Verify para revisión independiente del código real.

## Impact

- Afecta la lógica de `ProposalFeasibilityService` y las transiciones coordinadas por `orchestration_coordinator.py`, junto con sus pruebas unitarias enfocadas.
- Afecta el diagnóstico/auditoría asociado a la evaluación de factibilidad y la transición `IMPLEMENTING` → `VERIFYING`; no añade estados, proveedores, tablas ni workflows paralelos.
- Conserva el contrato de gates humanos: las decisiones materiales siguen requiriendo autorización del operador y las opciones nativas se preservan.
