# Tasks

## 1. Ledger and authorized registration

- [x] 1.1 Inspect the existing Run event/action model, Alembic history, writers, readers, authentication and authorization boundaries; record the Change Removal Ledger and verify the selected ledger is the only durable authority using targeted searches over `src/minime/db/models.py`, `src/minime/db/repository.py`, `src/minime/domain/models.py`, `src/minime/services/watchdog_service.py`, and their focused tests.
- [x] 1.2 Implement the authenticated, project/Run/stage/attempt-validated external intervention registration through the existing ledger, including sanitized evidence, explicit external origin, append-only persistence, and no Run/claim/dispatch mutation; verify with `pytest tests/test_external_run_intervention_telemetry.py`.
- [x] 1.3 Implement idempotent replay and conflicting-ID rejection, including two-project isolation and negative cases for governance, diagnostics, failed attempts, and Watchdog-origin interventions; verify with `pytest tests/test_external_run_intervention_telemetry.py`.
- [x] 1.4 If the inspected ledger lacks a required field or unique key, add the minimal Alembic migration while preserving historical rows and verify offline generation with `alembic upgrade head --sql` plus `pytest tests/test_external_run_intervention_telemetry.py`.

## 2. Shared guidance and Watchdog separation

- [x] 2.1 Connect Codex and Antigravity's existing operational guidance to the same authorized registration contract without adding a command parser or provider-specific rescue route; verify the installed guidance references and registration contract with `rg -n "rescate|external.*intervention|intervention" .agents .agent src tests` and `pytest tests/test_external_run_intervention_telemetry.py`.
- [x] 2.2 Preserve Watchdog's existing origin and append-only diagnosis path while preventing external registration from invoking scheduler, Watchdog, claims, or stage transitions; verify Watchdog regression and negative classification with `pytest tests/test_watchdog_service.py tests/test_watchdog_repository.py tests/test_external_run_intervention_telemetry.py`.

## 3. Autonomy projection

- [x] 3.1 Extend `TemporalMultiseriesTelemetryService` to consume same-Run/same-stage external evidence, classify confirmed rescues versus attempts/unverified records, preserve Watchdog and governance categories, and expose actor breakdown and coverage limitations without historical backfill; verify focused service behavior with `pytest tests/test_temporal_multiseries_telemetry.py tests/test_external_run_intervention_telemetry.py`.
- [x] 3.2 Add or update the API/projection E2E fixture for two projects, confirmed rescue, Watchdog recovery, governance, insufficient evidence, replay, and no cross-project contamination; verify the exact browser/API scenario with `npm --prefix frontend run test:e2e -- e2e/dashboard-temporal-telemetry.spec.ts e2e/external-run-intervention-telemetry.spec.ts`.
- [x] 3.3 Verify the changed projection remains compatible with the existing Dashboard contract and does not alter Trabajo Actual navigation; verify only the affected browser specs with `npm --prefix frontend run test:e2e -- e2e/dashboard-temporal-telemetry.spec.ts e2e/dashboard-autonomy-chart.spec.ts`.

## 4. Change-scoped evidence and retirement

- [x] 4.1 Remove only duplicate writers/readers or compatibility paths proven obsolete by the new ledger authority, retain Watchdog and historical audit facts with a documented reason, and verify no duplicate active writer remains with targeted `rg` searches plus `pytest tests/test_external_run_intervention_telemetry.py tests/test_watchdog_service.py`.
- [x] 4.2 Run the complete Change-scoped backend, persistence, Watchdog, projection, and browser checks listed in tasks 1.2–3.3, capture command, exit code, observable effects, and candidate SHA, and verify `openspec validate --type change --strict req-836-telemetria-registrar-rescates-externos-p` succeeds.
