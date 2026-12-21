# Tasks

## 1. Backend settled-cost read projection

- [x] 1.1 Fix `TemporalMultiseriesTelemetryService` `cost` aggregation and extend the Dashboard cost read projection in `src/minime/services/dashboard_service.py` / `src/minime/api/app.py` to sum unique `budget_ledger` entries in USD with `Decimal` precision (never averaging), including failed/cancelled runs and retry charges, and grouping unattributed charges under «Sin atribuir».
- [x] 1.2 Expose consistent range total, mutually-exclusive breakdown (`by_project` or `by_model`), and run/stage/retry detail preserving `window_days` and `project_id` filters without provider/model/executor/project special cases; verify reconciliation, explicit zero vs. missing vs. «Sin atribuir», and no-duplicate retry behavior in `pytest tests/test_dashboard_settled_cost.py`.

## 2. Shared Chart.js 4 component and Dashboard Costos integration

- [x] 2.1 Install `chart.js` v4 directly in `frontend/package.json` without updating Angular 18.2 or adding a wrapper library, and create the minimal shared Chart.js component keeping a single instance per mount with in-place updates (`chart.update('none')`) and preserved selection across refreshes.
- [x] 2.2 Integrate the Chart.js stacked bar chart, breakdown toggle (`Por proyecto` / `Por proveedor / modelo`), run/stage/retry detail, «Sin atribuir» visibility, pointer/touch/keyboard interaction, and accessible textual alternative for the `cost` dimension in `frontend/src/app/features/dashboard/dashboard.component.ts`, keeping Time and Quality charts untouched.

## 3. Focused verification

- [x] 3.1 Add and run focused frontend unit tests for Chart.js single-instance updates, selection preservation, reconciliation totals, and untouched Time/Quality views with `node --test frontend/tests/dashboard-settled-cost.test.mjs`, and compile Angular 18.2 with `npm --prefix frontend run build`.
- [x] 3.2 Add and run a focused Playwright browser E2E test with controlled ledger fixtures (no model calls) verifying stacked-bar/detail reconciliation and flicker-free refresh with selection preserved using `npm --prefix frontend run test:e2e -- e2e/dashboard-settled-cost.spec.ts`, and validate with `openspec validate issue-750-dashboard-settled-cost-chartjs --strict`.
