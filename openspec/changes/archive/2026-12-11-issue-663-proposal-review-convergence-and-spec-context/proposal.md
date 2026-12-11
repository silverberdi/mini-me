## Why

Las ejecuciones reales mostraron que la revisión de propuestas puede bloquear por hallazgos exclusivamente menores y, al reanudar una corrección autorizada, volver a llamar al revisor antes de ejecutar OpenSpec Update. Además, quien propone carece del inventario visible de las specs existentes relacionadas, lo que provoca omisiones sustantivas evitables.

## What Changes

- Hacer no bloqueantes los resultados válidos de revisión de propuesta que no contengan hallazgos `BLOCKER` o `MAJOR`, sin escalamiento humano ni consumo de rondas por hallazgos `MINOR` aislados.
- Garantizar que una revisión pendiente (`pending_proposal_revision`) ejecute primero la corrección con el workflow nativo OpenSpec Update y que solo después se despache una nueva revisión independiente.
- Entregar al workflow nativo Propose/Update un inventario breve y de solo lectura de los archivos `openspec/specs/*/spec.md` pertinentes al Change.
- Mantener el tratamiento fail-closed de resultados malformados o ambiguos y la autoridad de los workflows nativos de OpenSpec.

## Capabilities

### New Capabilities

### Modified Capabilities

- `openspec-native-propose`: convergencia de revisiones de propuesta, orden obligatorio de corrección nativa antes de re-revisión y contexto de specs relacionadas para Propose/Update.

## Impact

- Coordinación de la etapa `PROPOSAL_REVIEW`, el estado de revisión/corrección pendiente y el contexto enviado al agente de pensamiento en `src/minime/services/orchestration_coordinator.py`.
- Pruebas enfocadas de convergencia de revisión, reentrada del Run y contexto de OpenSpec. No cambia API pública, persistencia de dominio, proveedores ni workflows OpenSpec.
