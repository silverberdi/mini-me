# Design

## Authority and projection

Reuse `RefreshService.projects`, `RefreshService.allRuns`, `projectProgressMap`, and the existing request maps. The project API's `active_run` is the authoritative membership signal. A small component computed projection joins that `run_id` to an active Run with the same `project_id`; it never performs a global `find(run => run.is_active)`.

## Presentation

Replace the old project-independent active-change and separate progress sections with one CSS grid using `grid-cols-1 md:grid-cols-2 xl:grid-cols-3`. Cards remain read-only and retain existing stage labels, status styling, progress calculation, and human-gate predicate. Unknown or absent data is rendered as an explicit unavailable state. No new API, store, persistence, scheduler control, or navigation action is introduced.

## Verification

Focused Node source tests cover the projection contract and absence of the global Run selection. Playwright uses private route fixtures to observe four projects in 3+1, 2+2, and 1-column layouts, no-run/progress-empty states, independent human gate vs capacity wait, and a reconnect update scoped to one project.
