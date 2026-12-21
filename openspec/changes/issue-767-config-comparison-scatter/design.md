# Design

## Context

See `proposal.md` for motivation. Currently `OperationsDashboardService` (`src/minime/services/dashboard_service.py`) exposes `/api/v1/dashboard/overview` and `/api/v1/dashboard/telemetry` (`autonomy`, `time`, `cost`) using `RequestScopedReadUow` for batch reads. The Angular 18.2 frontend renders Chart.js 4.6.3 directly via `LineChartComponent` and `StackedBarChartComponent` without third-party wrappers.

## Goals / Non-Goals

**Goals:**
- Provide a dedicated read-only backend projection (`ConfigurationComparisonService`) and endpoint `GET /api/v1/dashboard/configuration-comparison` reusing `RequestScopedReadUow` without N+1 queries.
- Derive Verification verdict strictly from persisted `OrchestrationStageEventModel` records for `VERIFY` stages (`STAGE_INVOCATION_STARTED`, `STAGE_INVOCATION_COMPLETED`, `STAGE_INVOCATION_FAILED`, and `VERIFYING -> IMPLEMENTING` transitions).
- Join `budget_ledger` unique settlements (`SETTLEMENT`, `BREACH_SETTLEMENT` with `reservation_id` or `usage_identity`) by `run_id` / `job_id` / `change_id`, preserving `USD 0` only when a verified zero settlement exists.
- Render an independent Chart.js 4 scatter component (`ScatterChartComponent`) in `DashboardComponent` with distinct point colors and shapes, filters, unplotted summary, group `n`/coverage summary, and accessible table.

**Non-Goals:**
- Replacing or modifying the 3 existing temporal effectiveness charts (`autonomy`, `time`, `cost`).
- Fabricating historical benchmark cohorts, synthetic durations, or estimated costs from tokens.
- Provider/model-specific hardcoded `if/elif` branches; all configurations are handled uniformly via `(executor, provider, model)` tuples.
- Altering scheduler, queues, gates, agent profiles, or budget settlement logic.

## Decisions

1. **Dedicated read-only service & endpoint (`GET /api/v1/dashboard/configuration-comparison`)**:
   - *Rationale*: Keeps `TemporalMultiseriesTelemetryService` focused on bucketed time-series (`autonomy`, `time`, `cost`) while sharing `RequestScopedReadUow` batch preloading (`preload_run_telemetry`, memoized `projects`, `orchestration_runs`, `jobs`, `budget_ledger`, `budget_reservations`).
   - *Alternative considered*: Adding a 4th `dimension="comparison"` to `/api/v1/dashboard/telemetry`. Rejected because the scatter view is not bucketed by calendar day/week and Issue #767 requires it to be independent of the 3 existing charts.
2. **Verification verdict state machine over `OrchestrationStageEventModel`**:
   - *Rationale*: Inspects chronological `VERIFY` stage invocations and `VERIFYING -> IMPLEMENTING` discrepancy transitions. Technical retries on `VERIFY` (e.g., process recovery or aborted attempt without a `VERIFY` discrepancy transition or non-empty `findings`) do not count as rework. Only a `VERIFY` failure/discrepancy followed by return to `IMPLEMENTING` and a subsequent `VERIFY` approval yields `approved_after_rework`.
3. **Effective configuration & mixed detection**:
   - *Rationale*: Collects distinct `(provider, model)` pairs from `STAGE_INVOCATION_STARTED` (`provider_id`, `model_id`) and run-linked `budget_ledger` entries (`provider`, `canonical_model_identity`), plus `executor` from invocation/job metadata. If >1 distinct model identity is observed for the run, it is grouped under `mixed` (`Configuración mixta`) with constituent details preserved in metadata.
4. **Explicit cohort extraction without historical fabrication**:
   - *Rationale*: Reads `benchmark_scenario` or `work_cohort` from `run.stop_details` when explicitly persisted, or a verified complete `TaskClassificationSnapshotModel` (`complexity` + `surface_kind`) when linked. Runs without an explicit cohort remain explorable (`cohort_id: null`) and disable any configuration ranking.
5. **Direct Chart.js 4 `ScatterChartComponent`**:
   - *Rationale*: Registers `ScatterController`, `PointElement`, `LinearScale`, `Tooltip`, `Legend` directly from `chart.js` in Angular 18.2, matching `LineChartComponent` and `StackedBarChartComponent`. Uses distinct `pointStyle` (`circle`, `triangle`, `rectRot`, `crossRot`) and colors for the 4 Verification verdicts.

## Risks / Trade-offs

- [Runs with `budget_ledger` entries linked only by `(project_id, change_id)` across multiple runs of the same change] → Prefer `reservation.run_id` and `job_id` linkage first; fall back to `(project_id, change_id)` only when a single run matches that `(project_id, change_name)` (matching `SettledCostProjectionService`), otherwise mark cost as unattributed/unplotted rather than double-counting.
- [Historical runs without `RUN_COMPLETED` event] → For non-active `FAILED`/`CANCELLED` runs, accept `run.updated_at` or terminal stage event timestamp only when strictly after `run.created_at`; otherwise place in unplotted summary (`sin duración confiable`).
