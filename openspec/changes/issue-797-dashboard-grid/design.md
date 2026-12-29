# Design

## Authority and projection

Reuse `RefreshService.projects`, `RefreshService.allRuns`, `projectProgressMap`, and the existing request maps. The project API's `active_run` is the authoritative membership signal. A small component computed projection joins that `run_id` to an active Run with the same `project_id`; it never performs a global `find(run => run.is_active)`.

## Presentation

Replace the old project-independent active-change and separate progress sections with a two-tab dashboard. “Trabajo activo” is selected by default and owns the responsive CSS grid using `grid-cols-1 md:grid-cols-2 xl:grid-cols-3`; “Telemetría y cuota” owns the existing telemetry/chart/filter/gauge markup and calculations without changing their data sources. Tabs use native buttons with `role=tab`, `aria-selected`, `aria-controls`, and keyboard focus styles.

Cards remain compact and read-only except for the existing human-gate route. The card shows project name, measured general percentage and bar only when the project progress entry has a total (including a real 0%), one change/issue row with stage aligned at the right, and one issue-progress/status row. `WAITING_CAPACITY` is rendered as a technical wait and never as “En curso”. A project with no run shows “Sin ejecución en curso”. A human-required run renders “Requiere atención” as the only card link to `/trabajo-actual?run=<run_id>&project=<project_id>`; technical waits have no link. No global human-attention banner remains on Dashboard.

## Verification

Focused Node source tests cover the projection contract, absence of the global Run selection, and the compact/tab contracts. Playwright uses private route fixtures to observe 3, 6, and 8 active projects in 3/2/1-column layouts, no-run and no-evidence states, two independent human gates, human-gate navigation identity, capacity wait status, telemetry tab preservation, and a reconnect update scoped to one project.
