# Design

## Context

`LineChartComponent` (`frontend/src/app/shared/line-chart/line-chart.component.ts`) ya existe con Chart.js 4 directo para `autonomy`. En `DashboardComponent` (`frontend/src/app/features/dashboard/dashboard.component.ts`), solo `selectedDimension() === 'time'` sigue usando el `<svg>` antiguo.

## Goals / Non-Goals

**Goals:**
- Reutilizar `LineChartComponent` parametrizando `unit` (`'%'` | `' min'`) y `yMax` (`number | null`, siendo `100` para autonomía y `null` para escala automática desde `0` en `min`).
- Conectar `selectedDimension() === 'time'` a `<app-line-chart>`, conservando `visibleSeries`, `toggleSeries`/`soloSeries`/`restoreSeries`, `telemetry-coverage-limitation`, `temporal-measure-definitions`, `telemetry-comparable-baseline` y detalle del punto seleccionado (`temporalPointEvidence`) sin parpadeo.
- Retirar el `<svg>` obsoleto y sus helpers (`seriesPoints`, `pointX`, `pointY`, `yMaxLabel`, `yMidLabel`, `yMinLabel`, `temporalTimeAxisLabel`) de `DashboardComponent`.

**Non-Goals:**
- Tocar backend, API, proyecciones, fórmulas, percentiles o cuellos de botella por etapa (#768).
- Alterar Costos (#750) o Calidad / Autonomía (#751).

## Decisions

1. **Parametrización mínima de `LineChartComponent`:**
   - `@Input() unit = '%'` y `@Input() yMax: number | null = 100`.
   - En `ngAfterViewInit` y `ngOnChanges`, aplicar `y.max` solo si `yMax !== null` (`beginAtZero: true`) y formatear ticks/tooltip/tabla `sr-only` con `unit` (p. ej. `42 min` vs `100%`).
2. **Integración y retiro limpio en `DashboardComponent`:**
   - Reemplazar el `<div *ngIf="selectedDimension() === 'time'">` con `<app-line-chart [unit]="' min'" [yMax]="null" ...>` y detalle del punto seleccionado (`timeSelectedPointDetails()`).
   - Eliminar el bloque `<svg>` y los métodos exclusivos de coordenadas SVG sin dejar código muerto.
