# Design

## Context

See `proposal.md` for motivation. Currently `TemporalMultiseriesTelemetryService` computes Run-level `total_elapsed_ms`, `effective_work_ms`, and `observed_wait_ms` for the `Tiempos de Entrega` chart, but does not break them down by pipeline stage or separate `capacity_wait` vs `human_approval_wait` vs `other_observed_wait` vs `uncovered_span`.

## Goals / Non-Goals

**Goals:**
- Provide `StageBottleneckService` (`src/minime/services/stage_bottleneck_service.py`) reusing `RequestScopedReadUow` (`preload_run_telemetry`) and `GET /api/v1/dashboard/stage-bottlenecks`.
- Merge overlapping `[start, end]` intervals per `(run_id, stage, category)` so duplicated or concurrent stage invocations within a Run never double-count minutes.
- Flag contradictory intervals (`end_at < start_at`, unmatched wait end without start, or inverted stage bounds) and exclude them from totals.
- Reuse `StackedBarChartComponent` (`frontend/src/app/shared/stacked-bar-chart/stacked-bar-chart.component.ts`) with a configurable `valueMode: 'usd' | 'minutes_run'` so Chart.js 4 is used directly without wrappers.

**Non-Goals:**
- Altering `TemporalMultiseriesTelemetryService` or the existing `Tiempos de Entrega`, `Calidad / Autonomía`, or `Costo liquidado` charts.
- Deducing waits by subtracting `effective_work` from `total_elapsed` when explicit wait events are absent.
- Equating `min-run` aggregates to wall-clock elapsed time across parallel runs.

## Decisions

1. **Interval extraction from `OrchestrationStageEventModel`**:
   - *Effective work*: `STAGE_INVOCATION_STARTED` + terminal (`STAGE_INVOCATION_COMPLETED`, `STAGE_INVOCATION_FAILED`, `STAGE_INVOCATION_HUMAN_REQUIRED`, `STAGE_INVOCATION_ABANDONED`) paired by `attempt_id`, attributed to the invocation's stage (`VERIFY`, `IMPLEMENTING`, `PROPOSING`, etc.).
   - *Human approval wait*: `HUMAN_GATE_WAIT_STARTED` + `HUMAN_GATE_WAIT_RESOLVED` paired by `gate_id` (falling back to the stage active at start time). An authorization grant without a prior `HUMAN_GATE_WAIT_STARTED` is ignored as wait duration.
   - *Capacity wait*: `CAPACITY_WAIT_STARTED` + `CAPACITY_WAIT_RESOLVED` (or `STAGE_TRANSITION` entering/leaving `WAITING_CAPACITY` with explicit `wait_id` / stage context) when both start and end timestamps exist.
   - *Other observed wait*: `OBSERVED_WAIT_STARTED` + `OBSERVED_WAIT_RESOLVED` or explicit wait intervals with `start_at` and `end_at` not classified above.
   - *Dispatch wait*: When `run.created_at` precedes the first `STAGE_INVOCATION_STARTED` or first `STAGE_TRANSITION` leaving `ADMITTED` (and there is an explicit `DISPATCH_WAIT_STARTED`/`RESOLVED` or `ADMITTED -> <stage>` transition with `start >= created_at`), attribute that pre-stage span to `Espera de despacho` (`DISPATCH`).
   - *Uncovered span*: When a stage has verified boundaries `[stage_start, stage_end]` (`stage_end >= stage_start`), any gap within `[stage_start, stage_end]` not covered by the union of measured intervals is `uncovered_span`. If stage boundaries are unknown, mark `(run_id, stage)` as `unmeasured` (`sin medición`) outside the total.
2. **Reuse `StackedBarChartComponent` in 5th Dashboard tab**:
   - *Rationale*: Keeps Chart.js 4 direct registration (`BarController`, `BarElement`, `CategoryScale`, `LinearScale`, `Tooltip`, `Legend`) and avoids duplicating chart code.

## Risks / Trade-offs

- [Parallel runs summing above wall-clock time] → Explicitly label axes, tooltips, totals, and banner in `min-run` (`minutos-run`) and list each contributing run/interval on bar selection.
