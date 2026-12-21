# Proposal

## Why

La gráfica de Costos actual del Dashboard promedia valores en `TemporalMultiseriesTelemetryService._point()` en lugar de sumar cargos liquidados únicos del ledger, y se renderiza mediante un SVG artesanal sin desglose reconciliable ni detalle por run/etapa/reintento. El Issue #750 inicia la migración de gráficas del Dashboard (1/3) reemplazando únicamente la gráfica de Costos con Chart.js 4 directo en Angular 18.2 y una proyección de lectura reconciliable sobre `budget_ledger`.

## What Changes

- **Proyección de lectura de costo liquidado real:** exponer en la lectura del Dashboard (`/api/v1/dashboard/overview` / `OperationsDashboardService` / `TemporalMultiseriesTelemetryService`) los cargos liquidados únicos de `budget_ledger` en USD con precisión decimal preservada hasta la presentación, sin promediar ni duplicar reintentos, incluyendo runs fallidos/cancelados y agrupando cargos sin atribución verificable en «Sin atribuir».
- **Resumen global y detalle por proyecto/run:** permitir barras apiladas por período con el total liquidado en USD y desglose seleccionable por proyecto **o** por proveedor/modelo efectivo (nunca ambos a la vez como sumandos), más detalle por run y etapa con modelo efectivo y cargos de reintento cuando exista vínculo verificable, conservando los filtros de período y proyecto entre resumen y detalle.
- **Base común mínima de Chart.js 4:** instalar `chart.js` v4 directo en `frontend/package.json` (Angular 18.2 sin actualizar Angular ni añadir wrappers) y crear un componente compartido mínimo que mantenga una instancia por montaje, actualice datos in-place sin parpadeo ni pérdida de selección al refrescar, soporte puntero/toque/teclado y ofrezca alternativa textual accesible.
- **Alcance estricto:** migrar únicamente la dimensión Costos en `DashboardComponent`; dejar intactas las vistas/gráficas de Tiempos (#752) y Calidad (#751), sin modificar liquidación, reglas de presupuesto, relojes, ejecución, providers, perfiles ni cola.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `execution-operations-dashboard`: reemplazar la presentación de Costos en Dashboard por barras apiladas de gasto liquidado real con Chart.js 4, desglose seleccionable por proyecto o proveedor/modelo efectivo, detalle por run/etapa/reintento, categoría explícita «Sin atribuir» y actualización estable sin parpadeo ni pérdida de selección.
- `temporal-multiseries-telemetry`: corregir la dimensión `cost` para que agregue cargos liquidados únicos del ledger en USD con precisión decimal (sin promediar ni sumar promedios) y exponga reconciliación consistente entre resumen global, desglose y detalle.

## Impact

- **Backend (solo lectura):** `src/minime/services/temporal_multiseries_telemetry_service.py`, `src/minime/services/dashboard_service.py` y esquemas/rutas de `/api/v1/dashboard/overview` en `src/minime/api/app.py`.
- **Frontend:** `frontend/package.json` (`chart.js` v4), componente mínimo compartido de Chart.js en `frontend/src/app/shared/` y dimensión `cost` en `frontend/src/app/features/dashboard/dashboard.component.ts`.
- **Tests:** pruebas unitarias/integración enfocadas de conciliación del ledger en `tests/test_dashboard_settled_cost.py`, compilación Angular 18.2, pruebas `node --test` y Playwright E2E local con datos controlados sin llamadas a modelos.
