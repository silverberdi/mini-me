# Proposal

## Why

La gráfica existente de `Tiempos de Entrega` muestra cuánto duró un Run en total, pero no permite distinguir si el tiempo se consumió en trabajo efectivo o en esperas por capacidad, aprobación humana, despacho u otras causas, ni en qué etapa específica ocurrió el cuello de botella. Esto impide diagnosticar demoras sin confundir intervalos solapados, esperas no medidas o ejecuciones paralelas.

## What Changes

- Agregar una nueva proyección de solo lectura en backend (`StageBottleneckService`) y endpoint autenticado `GET /api/v1/dashboard/stage-bottlenecks` sobre `RequestScopedReadUow` que:
  - Desglosa los minutos observados por etapa (incluyendo `Espera de despacho` previa a la primera etapa cuando exista evidencia) en cinco categorías disjuntas: `effective_work`, `capacity_wait`, `human_approval_wait`, `other_observed_wait` y `uncovered_span` (cuando los límites de etapa son conocidos).
  - Excluye del total desglosado tramos sin marca de tiempo, autorizaciones puntuales sin intervalo de espera y evidencia contradictoria; marca ejecuciones/etapas sin límites conocidos como `sin medición` fuera del total.
  - Fusiona intervalos solapados del mismo Run por categoría y etapa para no duplicar tiempo, y etiqueta los agregados explícitamente en `minutos-run` (`min-run`).
  - Expone el detalle trazable por Run e intervalo (inicio, fin, duración y origen de evidencia) al seleccionar una etapa.
- Agregar en Angular 18.2 una vista independiente de barras apiladas reutilizando `StackedBarChartComponent` (Chart.js 4 directo) como 5ª pestaña (`5. Cuellos de Botella (Etapas)`) en `DashboardComponent`, con filtros por período y proyecto, métricas de runs/cobertura/sin medición y panel de detalle por Run e intervalo, sin alterar las tres gráficas existentes.

## Capabilities

### New Capabilities

<!-- Ninguna: el comportamiento pertenece al contrato existente del Dashboard de operaciones. -->

### Modified Capabilities

- `execution-operations-dashboard`: Agrega el requisito de vista de cuellos de botella y esperas por etapa en barras apiladas (`min-run`) con desglose verificable y detalle trazable por Run e intervalo.

## Impact

- **Backend**:
  - Nuevo servicio `src/minime/services/stage_bottleneck_service.py` y método `get_stage_bottlenecks(...)` en `OperationsDashboardService` (`src/minime/services/dashboard_service.py`).
  - Nuevo endpoint `GET /api/v1/dashboard/stage-bottlenecks` en `src/minime/api/app.py`.
- **Frontend**:
  - Extensión mínima compatible en `StackedBarChartComponent` (`frontend/src/app/shared/stacked-bar-chart/stacked-bar-chart.component.ts`) para soportar unidad `min-run`.
  - Nuevos tipos y carga en `frontend/src/app/core/models.ts` y `frontend/src/app/core/refresh.service.ts`, y nueva pestaña independiente en `DashboardComponent` (`frontend/src/app/features/dashboard/dashboard.component.ts`).
- **Sin cambios destructivos**: No modifica Angular, no añade wrappers de Chart.js, no altera colas, gates, perfiles, cobros ni redefine las gráficas existentes.
