## Why

La presentación de `HUMAN_REQUIRED` está repartida entre el coordinador, la proyección del backend y una normalización propia de la vista. Esa fragmentación deja recomendaciones de Explore fuera de la decisión visible y ofrece explicaciones incompletas o genéricas en otros gates; el operador también debe copiar manualmente el contexto antes de analizarlo.

## What Changes

- Concentrar en `human_gate_projection.py` la proyección legible en español para Explore, Propose, ProposalReview, Apply, Verify, CodeReview y Recovery, conservando literalmente la pregunta, opciones y semántica de autorización nativas.
- Retirar del coordinador las reglas duplicadas de presentación de opciones, elementos afectados y campos estructurados; mantener allí la coordinación y el registro fiel del gate vigente.
- Propagar y mostrar `recommended_answer_es` o `recommended_answer` como recomendación informativa, sin convertirla en respuesta del operador ni en autorización.
- En `trabajo-actual`, añadir **Copiar gate** para copiar en texto legible la identidad disponible del proyecto/Run/Request, etapa, pregunta vigente, contexto, elementos afectados, opciones con sus consecuencias y recomendación. Mostrar confirmación al copiar y un resultado claro si el portapapeles no está disponible.
- Cubrir la proyección uniforme con pruebas unitarias enfocadas y verificar en navegador la recomendación y la copia del gate.

## Capabilities

### New Capabilities

Ninguna.

### Modified Capabilities

- `openspec-orchestration-continuity`: define la proyección uniforme de los gates vigentes, sus recomendaciones informativas y el acceso del operador a la información completa del gate.

## Impact

- Backend: `src/minime/services/human_gate_projection.py`, `src/minime/services/orchestration_coordinator.py` y las proyecciones API existentes que reutilizan el módulo.
- Frontend Angular: `frontend/src/app/features/trabajo-actual/human-gate-presentation.ts` y `trabajo-actual.component.ts`.
- Pruebas enfocadas existentes: `tests/test_human_gate_projection.py`, pruebas del coordinador y `frontend/e2e/human-gate-structured-presentation.spec.ts`.
- No requiere endpoints nuevos, cambios de esquema de base de datos ni cambios en la autoridad o valores de respuesta de los gates.
