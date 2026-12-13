## 1. Presentación pura de barras de progreso

- [x] 1.1 Añadir helpers puros `getGlobalPipelineProgress(stage)` y `getNonOpenSpecStageProgress(run)` en `frontend/src/app/shared/pipeline-stage-presentation.ts` (cubriendo también ilustraciones/etiquetas para `POST_PR1_E2E_PENDING`, `PR1_PENDING`, `DOC_CLOSING`, `PR2_PENDING` sin romper `PIPELINE_STAGES` ni `DashboardComponent`).

## 2. Vista Trabajo Actual

- [x] 2.1 Reemplazar la grilla de 10 tarjetas en `frontend/src/app/features/trabajo-actual/trabajo-actual.component.ts` por la barra de progreso global del flujo, conservando el estado vigente (`data-testid="current-run-stage"`) y la imagen por stage (`data-testid="stage-illustration"`).
- [x] 2.2 Renderizar la segunda barra reactiva en `TrabajoActualComponent` únicamente cuando `getNonOpenSpecStageProgress(run)` retorne progreso observable (etapas no-OpenSpec), ocultándola en etapas OpenSpec.

## 3. Verificación acotada

- [x] 3.1 Añadir y ejecutar pruebas unitarias en `frontend/tests/progress-bars-presentation.test.mjs` verificando barra global, barra no-OpenSpec con checks reales y ausencia de segunda barra en etapas OpenSpec.
- [x] 3.2 Ejecutar `node --test frontend/tests/progress-bars-presentation.test.mjs` y `npm --prefix frontend run build`.
