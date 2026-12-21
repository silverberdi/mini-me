# Proposal

## Why

La dimensión `Calidad / Autonomía` del Dashboard todavía se renderiza con un `<svg>` artesanal, mientras la base de Chart.js 4 directo en Angular 18.2 ya fue introducida en #750 para Costos. El Issue #751 (2/3) migra únicamente el renderizado de `Calidad / Autonomía` a Chart.js 4 conservando exactamente los mismos porcentajes, series, cobertura parcial y resumen de resultados de autonomía, sin cambiar la métrica ni tocar el backend.

## What Changes

- **Componente mínimo de líneas en Chart.js 4:** extender la base compartida de Chart.js 4 en `frontend/src/app/shared/` (directo sobre Angular 18.2, sin wrappers) con soporte de gráfica de líneas porcentual (0–100%), puntos faltantes como `null` (sin convertir a cero ni interpolar), una única instancia por montaje y actualización in-place (`chart.update('none')`) que preserve el punto seleccionado al refrescar, acceso por puntero/toque/teclado y alternativa textual accesible.
- **Migración exclusiva de `Calidad / Autonomía` en Dashboard:** reemplazar el `<svg>` únicamente cuando `selectedDimension() === 'autonomy'`, conservando etiqueta, eje porcentual, series globales y por proyecto, filtros de ventana/serie (`toggleSeries`, `soloSeries`, `restoreSeries`), el aviso `telemetry-coverage-limitation` y el resumen `autonomy-outcome-summary`.
- **Alcance estricto:** no modificar backend, API, proyecciones, fórmulas, semántica, Tiempos (#752), Costos (#750) ni cruce de veredictos (#767).

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `execution-operations-dashboard`: migrar el renderizado de `Calidad / Autonomía` al componente Chart.js 4 conservando paridad exacta de series, porcentajes, faltantes (`null` vs. cero), resumen de autonomía, aviso de cobertura parcial, interacción por puntero/toque/teclado y selección estable sin parpadeo al refrescar.

## Impact

- **Frontend únicamente:** componente compartido de líneas Chart.js 4 en `frontend/src/app/shared/` y dimensión `autonomy` en `frontend/src/app/features/dashboard/dashboard.component.ts`.
- **Tests:** pruebas unitarias enfocadas en `frontend/tests/dashboard-autonomy-chart.test.mjs`, compilación Angular 18.2 y Playwright E2E acotado con datos controlados en `frontend/e2e/dashboard-autonomy-chart.spec.ts` (y paridad en `e2e/dashboard-temporal-telemetry.spec.ts`), sin llamadas a modelos ni URLs públicas.
