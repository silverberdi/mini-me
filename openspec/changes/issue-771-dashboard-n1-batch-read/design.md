# Design

## Context

`OperationsDashboardService.get_overview()` (`src/minime/services/dashboard_service.py`) ejecuta actualmente:
- Lecturas por proyecto en bucle (`changes`, `jobs`, `reviews`, `audits`).
- `get_cost_projection(project_id)` (`budget_ledger` + `reviews`).
- `SettledCostProjectionService.project()` (`projects`, `orchestration_runs`, `jobs`, `budget_reservations`, `budget_ledger` por proyecto).
- `TemporalMultiseriesTelemetryService.project()` 3 veces (`autonomy`, `time`, `cost`), ejecutando `list_by_run(run_id)` y `budget_ledger.list_by_project(project_id)` una vez por cada run (~112+ runs).

## Goals / Non-Goals

**Goals:**
- Eliminar las consultas N+1 dentro de una petición usando carga en lote (`list_by_runs(run_ids)` con `IN (...)`) y un envoltorio ligero de lectura por petición (`_RequestScopedUow` o precarga compartida) que viva únicamente durante esa llamada.
- Preservar compatibilidad total con repositorios fake de pruebas que solo implementen `list_by_run(run_id)` / `list_by_project(project_id)`.
- Mantener paridad exacta en `cost`, `settled_cost` y `temporal_telemetry`.

**Non-Goals:**
- Caché entre peticiones (Redis, TTL en memoria en backend, etc.).
- Cambios en UI/frontend, fórmulas, esquema de BD o migraciones Alembic.

## Decisions

1. **Envoltorio de solo lectura por ámbito de petición (`RequestScopedReadUow`):**
   - Envuelve el `uow` real durante la ejecución de `get_overview()` (o una única invocación de `project()`).
   - Memoriza únicamente dentro de esa instancia las llamadas `projects.list_all()`, `orchestration_runs.list_runs()`, `jobs.list_by_project(pid)`, `budget_ledger.list_by_project(pid)`, `budget_reservations.list_by_project(pid)`, `reviews.list_by_project(pid, limit=...)` (cuando ya se leyó `>= limit`).
   - Al terminar `get_overview()`, la instancia se descarta, garantizando cero estado obsoleto entre peticiones.

2. **Carga en lote `list_by_runs(run_ids)` con fallback seguro:**
   - Añadir `list_by_runs(run_ids: Sequence[str]) -> dict[str, list[...]]` en `PostgresOrchestrationStageEventRepository` (`src/minime/db/repository.py`) y en `PostgresWatchdogRepository` (`src/minime/services/watchdog_repository.py`) usando una sola consulta `WHERE run_id IN (...)`.
   - En `TemporalMultiseriesTelemetryService.project()` (y en `RequestScopedReadUow`), precargar todos los eventos de etapa y acciones de Watchdog de los `run_ids` del conjunto de runs una sola vez mediante `list_by_runs` si existe, o con fallback a `list_by_run` si el repositorio de test no lo implementa.
