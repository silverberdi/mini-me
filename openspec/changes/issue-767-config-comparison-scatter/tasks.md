# Tasks

## 1. Backend Projection & API

- [x] 1.1 Implement `ConfigurationComparisonService` (`src/minime/services/configuration_comparison_service.py`) reusing `RequestScopedReadUow` to join `OrchestrationRun` by ID with observed total duration, unique `budget_ledger` settlements (including retries/failed runs, preserving USD 0 only when settled at zero), `VERIFY` verdict (`approved_first_pass`, `approved_after_rework`, `rejected`, `no_verdict` without conflating technical retries or PR/merge state), effective configuration (`executor`, `provider`, `model`, or `Configuración mixta`), explicit cohort (`n` and coverage, no ranking without a common cohort), and unplotted runs summary; verify with `pytest tests/test_configuration_comparison_service.py`.
- [x] 1.2 Expose `get_configuration_comparison(...)` on `OperationsDashboardService` (`src/minime/services/dashboard_service.py`) and register `GET /api/v1/dashboard/configuration-comparison` in `src/minime/api/app.py` with period, project, configuration, and cohort filters; verify with `pytest tests/test_configuration_comparison_api.py`.

## 2. Frontend Scatter View (Chart.js 4 + Angular 18.2)

- [x] 2.1 Create `ScatterChartComponent` (`frontend/src/app/shared/scatter-chart/scatter-chart.component.ts`) using Chart.js 4 (`ScatterController`, `PointElement`, `LinearScale`, `Tooltip`, `Legend`) directly without wrappers, encoding the 4 Verification verdicts with distinct colors and point shapes and emitting point selection; verify with `npm --prefix frontend run build`.
- [x] 2.2 Add configuration comparison types and API method to `frontend/src/app/core/models.ts` and `frontend/src/app/core/refresh.service.ts` (or `api.service.ts`), and render the independent configuration comparison scatter section in `DashboardComponent` (`frontend/src/app/features/dashboard/dashboard.component.ts`) with filters, group `n`/coverage summary, no-ranking notice when no common cohort is selected, unplotted runs summary, and accessible table with evidence links without altering the 3 existing charts; verify with `npm --prefix frontend run build` and `npx --prefix frontend playwright test frontend/e2e/dashboard_configuration_comparison.spec.ts` (or `npm --prefix frontend run test:e2e -- dashboard_configuration_comparison.spec.ts`).

## 3. End-to-End Verification

- [x] 3.1 Verify the full end-to-end backend + frontend flow with controlled data (comparable configurations in a shared cohort, multi-model mixed run, cheap `no_verdict` run, failed run with settled cost, unsettled run in unplotted summary, and exploratory no-cohort view without ranking) via `pytest tests/test_configuration_comparison_service.py tests/test_configuration_comparison_api.py` and the scoped Playwright E2E spec.
