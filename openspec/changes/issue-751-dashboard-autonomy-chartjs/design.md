# Design

## Context

El Issue #750 introdujo `chart.js` (`^4.4.0`) directo en `frontend/package.json` y `StackedBarChartComponent` (`frontend/src/app/shared/stacked-bar-chart/stacked-bar-chart.component.ts`). En `DashboardComponent` (`frontend/src/app/features/dashboard/dashboard.component.ts`), `selectedDimension() === 'autonomy'` todavía usa el `<svg>` compartido con `'time'`. `TemporalMultiseriesTelemetryService` ya entrega `TemporalTelemetryProjection` (`axis`, `series`, `points`, `autonomy_outcomes`, `coverage_limitations`, `comparable_since`) y no debe modificarse.

## Goals / Non-Goals

**Goals:**
- Renderizar `Calidad / Autonomía` con Chart.js 4 directo en Angular 18.2 manteniendo paridad 1:1 con los datos, porcentajes, series, leyenda (`toggleSeries`/`soloSeries`/`restoreSeries`), aviso de cobertura parcial y `autonomy-outcome-summary`.
- Representar los buckets sin punto para una serie como `null` (`spanGaps: false`) para no fabricar ceros ni interpolar faltantes.
- Mantener una sola instancia `Chart` por montaje y actualizarla in-place con `chart.update('none')`, preservando el punto seleccionado si sigue existiendo en el eje.
- Soportar puntero, toque, teclado (`ArrowLeft`, `ArrowRight`, `Escape`) y alternativa textual accesible (`sr-only` + detalle del punto seleccionado).

**Non-Goals:**
- Tocar backend, API, proyecciones, fórmulas, semántica o gates.
- Migrar `Tiempos` (#752) o implementar cruce de veredictos (#767).
- Añadir wrappers de terceros (`ng2-charts`, etc.) ni actualizar Angular.

## Decisions

1. **Componente mínimo `LineChartComponent` (`frontend/src/app/shared/line-chart/line-chart.component.ts`):**
   - Registra únicamente `LineController`, `LineElement`, `PointElement`, `CategoryScale`, `LinearScale`, `Tooltip`, `Legend` de `chart.js`.
   - Recibe `labels: string[]`, `datasets: LineChartDataset[]` (con `(number | null)[]`, color y `seriesId`), `selectedTimestamp: string | null`, y emite `timestampSelected`.
   - Escala Y fija `0`–`100` con formato `%`.
   - En `ngOnChanges`, actualiza `chart.data` in-place y llama `chart.update('none')` sin destruir el canvas ni parpadear.
   - Guarda segura para `canvas.getContext('2d')` en entornos sin DOM Canvas.

2. **Integración aislada en `DashboardComponent`:**
   - Para `selectedDimension() === 'autonomy'`, renderiza `<app-line-chart>` usando `visibleSeries` y `currentProjection.axis`, conservando la leyenda interactiva (`Mostrar u ocultar`, `Aislar`, `Restaurar`), `telemetry-coverage-limitation`, `telemetry-comparable-baseline`, `autonomy-outcome-summary` y detalle del punto seleccionado (`autonomyOutcomeSummary`).
   - El bloque `<svg>` queda restringido a `selectedDimension() === 'time'` hasta #752.
   - `selectedDimension() === 'cost'` permanece intacto.
