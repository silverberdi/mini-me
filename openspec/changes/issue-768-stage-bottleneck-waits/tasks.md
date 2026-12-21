# Tasks

## 1. Backend Stage Bottleneck Projection & API

- [x] 1.1 Implement `StageBottleneckService` (`src/minime/services/stage_bottleneck_service.py`) reusing `RequestScopedReadUow` to aggregate observed `min-run` by stage across `effective_work`, `capacity_wait`, `human_approval_wait`, `other_observed_wait`, `uncovered_span`, and `Espera de despacho`, merging overlapping intervals per run, excluding contradictory/untimed intervals, ignoring point-in-time grants without wait start, and reporting `sin medición` outside totals; verify with `pytest tests/test_stage_bottleneck_service.py`.
- [x] 1.2 Expose `get_stage_bottlenecks(...)` on `OperationsDashboardService` (`src/minime/services/dashboard_service.py`) and register `GET /api/v1/dashboard/stage-bottlenecks` in `src/minime/api/app.py` with `window_days` and `project_id` filters; verify with `pytest tests/test_stage_bottleneck_api.py`.

## 2. Frontend Stacked-Bar Bottleneck View (Chart.js 4 + Angular 18.2)

- [x] 2.1 Extend `StackedBarChartComponent` (`frontend/src/app/shared/stacked-bar-chart/stacked-bar-chart.component.ts`) with `@Input() valueMode: 'usd' | 'minutes_run' = 'usd'` preserving existing USD behavior and formatting `min-run` for stage bottlenecks; verify with `npm --prefix frontend run build`.
- [x] 2.2 Add stage bottleneck types and `loadStageBottlenecks(...)` to `frontend/src/app/core/models.ts` and `frontend/src/app/core/refresh.service.ts`, and render the independent `5. Cuellos de Botella (Etapas)` tab in `DashboardComponent` (`frontend/src/app/features/dashboard/dashboard.component.ts`) with period/project filters, coverage & `sin medición` summary, `min-run` notice, and per-run/interval detail on bar selection without altering existing charts; verify with `npm --prefix frontend test`, `npm --prefix frontend run build`, and `npm --prefix frontend run test:e2e -- e2e/dashboard-stage-bottlenecks.spec.ts`.

## 3. End-to-End Verification

- [x] 3.1 Verify all acceptance scenarios (capacity wait + approval wait + work, overlapping/duplicate/contradictory intervals, concurrent runs in `min-run`, pre-stage dispatch wait, and `sin medición` outside total) via `pytest tests/test_stage_bottleneck_service.py tests/test_stage_bottleneck_api.py` and `npm --prefix frontend run test:e2e -- e2e/dashboard-stage-bottlenecks.spec.ts`.
