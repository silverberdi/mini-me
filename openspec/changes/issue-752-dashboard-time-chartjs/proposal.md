# Proposal

## Why

La dimensión `Tiempos de Entrega` (`time`) es la última gráfica del Dashboard que sigue renderizada con un `<svg>` artesanal tras migrar Costos (#750) y Calidad / Autonomía (#751) a Chart.js 4 directo en Angular 18.2. El Issue #752 (3/3) migra únicamente su renderizado a Chart.js 4 conservando exactamente las series actuales de trabajo efectivo, tiempo total transcurrido y espera observada (`min`), sin añadir percentiles, cambiar agregaciones ni tocar el backend.

## What Changes

- **Parametrización mínima de `LineChartComponent`:** extender `frontend/src/app/shared/line-chart/line-chart.component.ts` (Chart.js 4 directo sobre Angular 18.2, sin wrappers) para soportar unidades configurables (`%` o `min`) y máximo de eje Y dinámico u opcional (`0–100` para autonomía o automático desde `0` para minutos), manteniendo `spanGaps: false` (faltantes como `null`), instancia única por montaje, `chart.update('none')`, puntero/toque/teclado y alternativa textual accesible.
- **Migración exclusiva de `Tiempos de Entrega` y retiro del SVG obsoleto:** conectar `<app-line-chart>` para `selectedDimension() === 'time'` en `frontend/src/app/features/dashboard/dashboard.component.ts`, conservando las series, valores, unidades (`min`), filtros de ventana/serie (`toggleSeries`, `soloSeries`, `restoreSeries`), avisos (`telemetry-coverage-limitation`, `temporal-measure-definitions`, `telemetry-comparable-baseline`) y selección estable de punto sin parpadeo, retirando el `<svg>` y helpers SVG obsoletos.
- **Alcance estricto:** no modificar backend, API, proyecciones, fórmulas, semántica, Costos (#750), Calidad (#751) ni análisis de cuellos de botella por etapa (#768).

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `execution-operations-dashboard`: migrar el renderizado de `Tiempos de Entrega` a Chart.js 4 conservando paridad exacta de trabajo efectivo, tiempo total y espera observada (`min`), faltantes como `null` (sin pasar a cero ni espera), controles de serie, interacción por puntero/toque/teclado y selección estable sin parpadeo al refrescar.

## Impact

- **Frontend únicamente:** `frontend/src/app/shared/line-chart/line-chart.component.ts` y `frontend/src/app/features/dashboard/dashboard.component.ts` (incluyendo retiro del `<svg>` obsoleto).
- **Tests:** `frontend/tests/dashboard-time-chart.test.mjs`, `frontend/e2e/dashboard-time-chart.spec.ts` y actualización de `frontend/e2e/dashboard-temporal-telemetry.spec.ts` para el canvas Chart.js de `Tiempos`, sin llamadas a modelos ni URLs públicas.
