# Proposal

## Why

En producción, `OperationsDashboardService.get_overview()` tarda ~6.40s por llamada debido a consultas SQL N+1 en `TemporalMultiseriesTelemetryService` (~4.48s entre 3 dimensiones), `SettledCostProjectionService` (~0.72s) y `OperationsDashboardService` (~1.20s): se invocan `list_by_run(run_id)` y `list_by_project(project_id)` repetidamente en bucle por cada run y por cada proyecto.

## What Changes

- **Lectura en lote de eventos y acciones por `run_ids`:** añadir `list_by_runs(run_ids)` en los repositorios PostgreSQL de eventos de etapa (`PostgresOrchestrationStageEventRepository`) y acciones/intervenciones Watchdog, con fallback compatible a `list_by_run(run_id)` para repositorios sin método batch.
- **Ámbito de lectura compartido por petición (sin caché entre peticiones):** precargar o reutilizar dentro de una única llamada a `OperationsDashboardService.get_overview()`, `SettledCostProjectionService.project()` y `TemporalMultiseriesTelemetryService.project()` las lecturas de `projects`, `orchestration_runs`, `jobs`, `budget_ledger`, `budget_reservations`, eventos de etapa y acciones de Watchdog, eliminando consultas repetidas en bucle.
- **Paridad funcional estricta:** mantener idénticas las salidas de `cost`, `settled_cost` y `temporal_telemetry` (`autonomy`, `time`, `cost`), sin alterar fórmulas, precisión decimal, reglas de exclusión ni introducir caché compartida entre peticiones.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `execution-operations-dashboard`: la proyección `/api/v1/dashboard/overview` debe reutilizar lecturas en lote dentro de una misma petición sin consultas repetidas en bucle ni caché compartida entre peticiones, preservando paridad exacta de `cost`, `settled_cost` y `temporal_telemetry`.
- `temporal-multiseries-telemetry`: las dimensiones `autonomy`, `time` y `cost` deben precargar en lote eventos de etapa, acciones de Watchdog y entradas de `budget_ledger` sin ejecutar consultas N+1 por cada run, preservando resultados idénticos.

## Impact

- **Backend (solo lectura):** `src/minime/db/repository.py`, `src/minime/services/watchdog_repository.py`, `src/minime/services/temporal_multiseries_telemetry_service.py`, `src/minime/services/settled_cost_projection.py`, `src/minime/services/dashboard_service.py`.
- **Tests:** pruebas enfocadas de paridad exacta, conteo de llamadas a repositorios (N+1 eliminado) y ausencia de caché entre peticiones en `tests/test_dashboard_overview_batch_read.py`, junto con `tests/test_dashboard_settled_cost.py`, `tests/test_temporal_multiseries_telemetry.py` y `tests/test_dashboard_cost.py`.
