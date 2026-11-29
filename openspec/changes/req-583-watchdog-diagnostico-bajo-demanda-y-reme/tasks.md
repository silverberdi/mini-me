# Tasks

## 1. Backend diagnosis and authorization

- [x] 1.1 Inspect and document all callers/writers for `WatchdogObservationService.observe`, the diagnose endpoint, `OperatorActionRecord`, and `notify_scheduler_wakeup`; preserve the canonical recovery and scheduler authorities. Evidence: bounded source inventory confirms passive CLI callers, the on-demand API, the operator-action repository writer, and the post-commit scheduler notification path.
- [x] 1.2 Extend the diagnose request contract to accept an explicit forced invocation and return a structured, sanitized outcome for automatic resumption, ineligible mechanical recovery, or human intervention. Evidence: API contract and focused service/API tests pass.
- [x] 1.3 Implement real-time forced inspection for `GONE`/dead processes, `recovery_hold`, and `PAUSED` Runs, including current candidate/stage/gate evidence and fail-closed handling of stale or ambiguous state. Evidence: forced observation tests and real PostgreSQL candidate-bound test pass.
- [x] 1.4 Persist one idempotent `RETRY`/`ACCEPTED` `OperatorActionRecord` with actor `system:watchdog_ondemand` for proven mechanical remediation, commit it transactionally, and invoke `notify_scheduler_wakeup` only after commit. Evidence: API idempotency test and PostgreSQL durability/action test pass.
- [x] 1.5 Ensure substantive review rejection, unresolved conflict, diagnostic-only mode, exhausted retry, and stale identity return explicit human-action reasons without synthetic retry records. Evidence: service/API paths are fail-closed and focused rejection/stale-state tests pass.

## 2. Default and PostgreSQL migration

- [x] 2.1 Change the canonical Watchdog threshold fallback/default in `src/minime/db/models.py` and `src/minime/services/watchdog_repository.py` from 15 to 3 while preserving explicit configured values. Evidence: unit coverage passes for the missing-settings fallback and configured values remain unchanged.
- [x] 2.2 Add the conservative Alembic revision that versions the singleton `watchdog_settings` default to 3 without rewriting existing explicit settings or deleting history; verify upgrade/rollback behavior. Evidence: isolated PostgreSQL upgrade/downgrade/upgrade verification passed; server default is 3 and the existing singleton value 15 is retained.

## 3. Frontend result presentation

- [x] 3.1 Update `frontend/src/app/features/trabajo-actual/trabajo-actual.component.ts` to send the explicit diagnosis request and render accepted/running/completed/error, automatic resumption, and the exact sanitized human-intervention reason. Evidence: frontend unit suite and bounded Playwright scenario pass against the built candidate assets.
- [x] 3.2 Remove or migrate only any duplicate UI/API retry path proven to be superseded, retaining the existing timeline, human gate, and no-data states. Evidence: route inventory and Playwright coverage confirm the existing timeline/gate/no-data behavior remains while the on-demand route uses the canonical action path.

## 4. Focused verification and evidence

- [x] 4.1 Extend `tests/test_watchdog_service.py` with forced-threshold bypass, orphan/dead process, paused recovery hold, non-recoverable review rejection, mechanical remediation, idempotency, and 3-minute default cases. Evidence: focused service/API coverage passes, including forced/current, recovery-hold, rejection, fallback, and idempotency behavior.
- [x] 4.2 Extend `tests/test_admin_diagnoses_api.py` with authenticated endpoint, transactional action record, actor/state, stale-state denial, wake-up notification, and precise response assertions. Evidence: focused API tests pass with exact actor/state/action assertions and stale-state handling.
- [x] 4.3 Run the relevant PostgreSQL integration tests for Watchdog settings, operator actions, and scheduler wake-up, capturing the persisted action and subsequent reconciliation effect; do not substitute mocks for this evidence. Evidence: bounded PostgreSQL suite passed `26 passed, 1 skipped`; the new candidate-bound durability test passed and scheduler wake-up tests were included.
- [x] 4.4 Add or update one bounded Playwright scenario in `frontend/e2e/watchdog-ui.spec.ts` that clicks the diagnosis control and observes the accepted automatic-resume result or the precise human-required reason in `Trabajo Actual`. Evidence: `npm --prefix frontend run test:e2e -- frontend/e2e/watchdog-ui.spec.ts` passed `2 passed`.
- [x] 4.5 Run only the relevant checks: `pytest tests/test_watchdog_service.py tests/test_admin_diagnoses_api.py`, the pertinent PostgreSQL Watchdog/scheduler tests, `npm --prefix frontend run test -- tests/...` for affected frontend tests, `npm --prefix frontend run test:e2e -- frontend/e2e/watchdog-ui.spec.ts`, and the configured frontend build; record observable invocation, exit status, and effects. Evidence: backend `26 passed, 1 skipped`, frontend `81 passed`, Playwright `2 passed`, and build exit 0.
- [x] 4.6 Verify no superseded duplicate caller/writer remains within scope, validate the complete OpenSpec change with the native CLI, and preserve candidate/run/action histories in the evidence. Evidence: bounded inventory and `git diff --check` pass; native strict validation reports valid with no issues; histories are asserted by the PostgreSQL tests.
