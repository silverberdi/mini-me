# Removal Ledger — Issue #653

## Replaced behavior

The time dimension currently mixes event `duration_ms`, `active_machine_duration_ms`, `stage_duration_ms`, and job-attempt duration as interchangeable values. Efficiency telemetry separately derives stage totals and labels the unmatched elapsed residual as idle/wait. Request metrics read `stop_details.duration_ms`. This Change replaces those conflicting Run-time projections with one interval-evidence calculation and three explicit measures.

## Old entrypoints, writers, and consumers

| Element | Reachability / evidence | Action |
|---|---|---|
| `TemporalMultiseriesTelemetryService._machine_duration` | Called by the Dashboard time projection; has semantic fallback chain and returns only one measure. | REMOVE after the three-series projection has passing focused API and browser evidence. |
| `EfficiencyTelemetryService.project_time_metrics` | Provider efficiency endpoint/service consumer; derives stage duration and residual wait. | MIGRATE its Run-time fields to canonical evidence; RETAIN provider-attempt duration as a separate provider productivity measure. |
| `ProjectionService.project_request_metrics` | No production caller found by static search; test-only references in `tests/test_f7_functional_operations.py`. | MIGRATE duration to canonical projection; preserve public response shape and explicit unavailable behavior. |
| Stage invocation and check duration writers | Durable `STAGE_INVOCATION_*` events and `CheckResult.duration_ms` are valid active-work sources. | RETAIN; admit only explicitly classified intervals with complete evidence. |
| Human gate resolution in `stop_details.resolved_human_gates` | Appended by `_clear_current_human_gate`; includes gate, stage, response, and `resolved_at`, but no immutable start/end interval pair. | MIGRATE wait evidence to append-only stage-event ledger; preserve old details unchanged. |
| Run terminal timestamp | `OrchestrationRun` has `created_at` and mutable `updated_at`, but no `started_at` / `completed_at`. Coordinator and CLI close paths persist completion; CLI does not append a terminal event. | MIGRATE to immutable `RUN_COMPLETED` ledger event; use immutable Run `created_at` as admitted start. |

## Durable history and migration owners

Retain all stage events, operator actions, SRE/Watchdog diagnoses, resolved gate details, Run/Job/attempt rows, provider-efficiency facts, and existing Alembic history. No destructive data migration or historical rewrite is authorized. Historical points are read-only and qualify only when existing evidence proves the new definitions.

## New authority

`TemporalMultiseriesTelemetryService` will be the single authority for autonomy classification and effective-work / elapsed / observed-wait observations. Dashboard, efficiency Run-time values, and Request duration will consume that calculation. PostgreSQL API and Dashboard Playwright evidence must pass before the replaced projection paths are removed.

## Actions and evidence

- Remove mixed duration fallback and residual-as-wait calculations after parity tests.
- Preserve legitimate per-provider attempt duration and immutable source records.
- Verify callers with `rg`, focused backend/PostgreSQL API tests, and `dashboard-temporal-telemetry.spec.ts`.
- Out-of-band rescue remains unobservable without authorized Run-linked evidence; API and UI must state that coverage limitation explicitly.
- Final state requires one reachable Run-time calculation, no silent fallback, no fabricated wait, and no mutation of historical evidence.
