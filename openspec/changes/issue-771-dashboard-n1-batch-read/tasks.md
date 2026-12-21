# Tasks

## 1. Batch repository methods for stage events and Watchdog actions

- [x] 1.1 Add `list_by_runs(run_ids)` batch query methods to `PostgresOrchestrationStageEventRepository` (`src/minime/db/repository.py`) and `PostgresWatchdogRepository` (`src/minime/services/watchdog_repository.py`) using bounded `IN (...)` queries without changing existing `list_by_run(run_id)` behavior.

## 2. Request-scoped read sharing and N+1 elimination

- [x] 2.1 Introduce a request-scoped read wrapper (discarded at the end of each call, no cross-request cache) and batch preloading in `TemporalMultiseriesTelemetryService`, `SettledCostProjectionService`, and `OperationsDashboardService.get_overview()` so `projects`, `orchestration_runs`, `jobs`, `budget_ledger`, `budget_reservations`, stage events, and Watchdog actions are never queried in per-run loops or duplicated across projections in the same request.

## 3. Focused verification

- [x] 3.1 Add focused tests in `tests/test_dashboard_overview_batch_read.py` verifying: (a) exact parity of `cost`, `settled_cost`, and `temporal_telemetry` (`autonomy`, `time`, `cost`) against baseline, (b) bounded batch call counts with zero per-run N+1 loops, and (c) fresh state on subsequent requests after a new commit (no cross-request cache); run `pytest tests/test_dashboard_overview_batch_read.py tests/test_dashboard_settled_cost.py tests/test_temporal_multiseries_telemetry.py tests/test_dashboard_cost.py`, `ruff check`, and `openspec validate issue-771-dashboard-n1-batch-read --strict`.
