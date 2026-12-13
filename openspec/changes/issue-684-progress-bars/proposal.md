## Why

En la vista de **Trabajo Actual**, la grilla actual de 10 tarjetas por stage ocupa espacio horizontal innecesario y no distingue visualmente entre el avance global del pipeline y el progreso real observable de etapas externas a OpenSpec (tests, checks requeridos de PR1 y E2E post-PR1). Reemplazar esas tarjetas por una barra de progreso global y añadir una segunda barra reactiva solo para etapas no-OpenSpec mejora la legibilidad sin invadir ni emular el progreso interno de los workflows nativos de OpenSpec.

## What Changes

- Reemplazar la grilla de tarjetas por stage en `TrabajoActualComponent` por una **barra de progreso global del flujo**, conservando la etiqueta de estado/etapa vigente y la ilustración por stage.
- Incorporar soporte completo de mapeo visual para las etapas actuales del pipeline (incluyendo `PR1_PENDING`, `POST_PR1_E2E_PENDING`, `DOC_CLOSING`, `PR2_PENDING`, `COMPLETED`).
- Añadir una **segunda barra de progreso reactiva** visible únicamente en etapas no-OpenSpec con hitos reales observables (`RUNNING_TESTS`, `RUNNING_CHECKS`, `PR1_PENDING` con `required_project_ci_checks`, `POST_PR1_E2E_PENDING` con `post_pr1_e2e_evidence`), sin renderizarla en etapas nativas de OpenSpec (`EXPLORING`, `PROPOSING`, `VALIDATING`, `IMPLEMENTING`, `VERIFYING`, `DOC_CLOSING`) y sin añadir schedulers ni porcentajes emulados.

## Capabilities

### New Capabilities

### Modified Capabilities
- `pwa-runs-and-pipeline-observability`: Reemplazar las tarjetas de fases en Trabajo Actual por una barra de progreso global conservando estado e imagen por stage, y mostrar una segunda barra reactiva solo en etapas no-OpenSpec con evidencia real.

## Impact

- Frontend: `frontend/src/app/shared/pipeline-stage-presentation.ts`, `frontend/src/app/features/trabajo-actual/trabajo-actual.component.ts`.
- Pruebas: `frontend/tests/progress-bars-presentation.test.mjs` y `npm --prefix frontend run build`.
