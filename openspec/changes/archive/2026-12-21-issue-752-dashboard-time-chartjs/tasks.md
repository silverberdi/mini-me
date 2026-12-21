# Tasks

## 1. Parameterize shared Chart.js 4 line component

- [x] 1.1 Parameterize `frontend/src/app/shared/line-chart/line-chart.component.ts` with `unit` and optional `yMax` (`null` for auto-scaling from `0` in minutes, `100` for `%`), preserving single `Chart` instance, `chart.update('none')`, `spanGaps: false` (`null` for missing periods), pointer/touch/keyboard navigation, and accessible `sr-only` table.

## 2. Dashboard Time migration and obsolete SVG retirement

- [x] 2.1 Integrate `<app-line-chart>` for `selectedDimension() === 'time'` in `frontend/src/app/features/dashboard/dashboard.component.ts`, preserving effective work, total elapsed, and observed wait series (`min`), `visibleSeries`, `toggleSeries`/`soloSeries`/`restoreSeries`, `temporal-measure-definitions`, `telemetry-coverage-limitation`, and selected point detail across refreshes, and remove the obsolete `<svg>` block and SVG-only coordinate helpers while keeping `autonomy` (#751) and `cost` (#750) unchanged.

## 3. Focused verification

- [x] 3.1 Add and run focused unit checks for Time Chart.js parity, `null` missing periods, single-instance updates, selection preservation, and obsolete SVG removal with `node --test frontend/tests/dashboard-time-chart.test.mjs`, and compile Angular 18.2 with `npm --prefix frontend run build`.
- [x] 3.2 Add and run focused Playwright E2E checks with controlled datasets (no public URLs or model calls) verifying parity, missing periods not turning into zero or wait, keyboard/touch interaction, and flicker-free selection preservation on refresh with `npm --prefix frontend run test:e2e -- e2e/dashboard-time-chart.spec.ts e2e/dashboard-temporal-telemetry.spec.ts`, and validate with `openspec validate issue-752-dashboard-time-chartjs --strict`.
