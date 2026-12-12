## 1. Durable invocation identity

- [x] 1.1 Resolve semantic role and the actual provider/model used at each stage dispatch boundary, and include only observed values in the existing `STAGE_INVOCATION_STARTED` evidence.
- [x] 1.2 Update restart and recovery invocation-start writers to preserve available role/provider/model identity without adding secrets or prompt contents.
- [x] 1.3 Add focused coordinator tests for identity capture, unavailable values, and start/terminal event pairing: `pytest tests/test_orchestration_coordinator.py -k 'invocation_identity or invocation_lifecycle'`.

## 2. Watchdog API projection

- [x] 2.1 Extend the existing watchdog response with a fail-closed active invocation projection and the latest separate worktree recovery/remediation event, scoped to the requested Run.
- [x] 2.2 Add focused API tests for unmatched/matched attempts, ambiguous or missing attempt identity, gates, terminal Runs, recovery history, and project/Run isolation: `pytest tests/test_watchdog_api.py tests/test_live_invocation_progress_api.py`.
- [x] 2.3 Verify the PostgreSQL-backed watchdog projection against persisted invocation events: `pytest tests/test_watchdog_postgres_e2e.py` and the persisted-event browser E2E in task 3.4.

## 3. Trabajo actual view

- [x] 3.1 Extend the watchdog response type and render observed role/provider/model, persisted start time, elapsed client duration, unavailable identity, and separate recovery history in Trabajo actual.
- [x] 3.2 Refresh watchdog data when event-backed Run state changes, and stop the elapsed-time timer when the selected Run changes or the component is destroyed.
- [x] 3.3 Add focused UI tests for active invocation, unavailable identity, recovery history, gate/terminal states, timer updates, and timer cleanup: `node --test frontend/tests/trabajo-actual-live-progress.test.mjs`.
- [x] 3.4 Add scoped browser E2E coverage for the active invocation and gate/terminal views using observable persisted fixture data: `npm --prefix frontend run test:e2e -- e2e/trabajo-actual-live-progress.spec.ts`.
