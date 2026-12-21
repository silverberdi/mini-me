# Tasks

## 1. Shared Chart.js 4 line component

- [x] 1.1 Create `frontend/src/app/shared/line-chart/line-chart.component.ts` using `chart.js` v4 directly on Angular 18.2 (no wrapper), registering `LineController`, `LineElement`, `PointElement`, `CategoryScale`, `LinearScale`, `Tooltip`, and `Legend`, keeping one `Chart` instance per mount, updating in place (`chart.update('none')`), leaving missing buckets as `null` (`spanGaps: false`), and supporting pointer/touch/keyboard (`ArrowLeft`, `ArrowRight`, `Escape`) plus an accessible textual table.

## 2. Dashboard Calidad / Autonomía migration

- [x] 2.1 Integrate `<app-line-chart>` for `selectedDimension() === 'autonomy'` in `frontend/src/app/features/dashboard/dashboard.component.ts`, preserving percentage axis (0–100%), global and per-project `visibleSeries`, `toggleSeries`/`soloSeries`/`restoreSeries`, `telemetry-coverage-limitation`, `autonomy-outcome-summary`, and selected point detail across refreshes, while keeping `time` (`#752`) and `cost` (`#750`) unchanged.

## 3. Focused verification

- [x] 3.1 Add and run focused unit checks for Chart.js line parity, `null` missing periods, single-instance updates, selection preservation, and untouched backend/Time/Cost paths with `node --test frontend/tests/dashboard-autonomy-chart.test.mjs`, and compile Angular 18.2 with `npm --prefix frontend run build`.
- [x] 3.2 Add and run focused Playwright E2E checks with controlled datasets (no public URLs or model calls) verifying parity, missing periods not turning into zero, keyboard/touch interaction, and flicker-free selection preservation on refresh with `npm --prefix frontend run test:e2e -- e2e/dashboard-autonomy-chart.spec.ts e2e/dashboard-temporal-telemetry.spec.ts`, and validate with `openspec validate issue-751-dashboard-autonomy-chartjs --strict`.
