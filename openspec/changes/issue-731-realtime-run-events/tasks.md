## 1. Map application state to reactive projections

- [x] 1.1 Inventory user-visible authoritative state and writers for Dashboard graphs/API-provider-model usage, Trabajo, Trabajo actual, Proyectos, Backlog, and Mejora Continua; record which updates use mutation responses, cross-process events, or independent provider observation.
- [x] 1.2 Define the scoped event-to-projection map for every listed view and state family, proving no visible state depends only on scheduler cadence; cover it in `node --test frontend/tests/application-wide-reactivity.test.mjs`.

## 2. Deliver committed changes across processes

- [ ] 2.1 Route uncovered committed mutations through transaction-bound, bounded notifications and add an independent refresh source for external provider/API usage observations; prove commit-only delivery and rollback/no-op suppression in focused tests for each changed writer.
- [x] 2.2 Extend the existing listener and authenticated SSE broker to validate and relay the scoped event map; prove malformed payload rejection and per-subscriber recovery in `pytest tests/test_postgres_run_event_listener.py tests/test_realtime_sse_events.py`.
- [ ] 2.3 Add reservation-change notifications through `PostgresBudgetReservationRepository`; prove create, material update, rollback, and no-op behavior in `pytest tests/test_budget_reservation_notifications.py`.

## 3. Keep all PWA views current

- [x] 3.1 Implement targeted event-to-projection refresh in `RefreshService` for every mapped state family and reconcile visible projections on EventSource open/reconnect; cover mapping and view isolation in `node --test frontend/tests/application-wide-reactivity.test.mjs frontend/tests/budget-reservation-refresh.test.mjs`.
- [x] 3.2 Show the authoritative active Run reservation status and recorded values in Trabajo actual without estimated costs; cover the projection in `node --test frontend/tests/budget-reservation-refresh.test.mjs`.
- [ ] 3.3 Verify Dashboard graphs/consumption, Trabajo, Trabajo actual, Proyectos, Backlog, and Mejora Continua update their affected data without resetting unrelated forms or using blind global polling in `node --test frontend/tests/application-wide-reactivity.test.mjs frontend/tests/realtime-sse-gate-feedback.test.mjs`; compile with `npm --prefix frontend run build`.

## 4. Prove end-to-end reactivity

- [ ] 4.1 Extend PostgreSQL E2E tests for committed stage/gate notifications, reservation changes, rollback behavior, and listener recovery in `pytest tests/test_run_transition_postgres_notify_e2e.py tests/test_budget_reservation_notifications.py`.
- [ ] 4.2 Add real multi-process Playwright coverage in `frontend/e2e/application-wide-reactivity.spec.ts` using authenticated browsers, the running API/SSE stream, disposable PostgreSQL, and separate state writers; assert Dashboard/API usage, project state, Mejora Continua, Run/gate, and reservation changes update only affected views without page reload or waiting for a scheduler tick.
- [ ] 4.3 Run the focused browser specs with `npm --prefix frontend run test:e2e -- e2e/application-wide-reactivity.spec.ts e2e/run-event-reconnect.spec.ts`, run the PostgreSQL tests from task 4.1, run `uv run ruff check` on touched Python files, and validate with `openspec validate issue-731-realtime-run-events --strict`.
