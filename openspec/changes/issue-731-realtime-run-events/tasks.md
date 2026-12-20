## 1. Publish committed reservation changes

- [ ] 1.1 Inventory reservation writers and identify the material persisted fields for creation, consumption, settlement, release, and status updates; route any bypassing writer through the existing repository boundary.
- [ ] 1.2 Add a bounded PostgreSQL reservation notification emitted transactionally for material reservation changes; prove commit delivery and no notification for rollback or no-op saves in `pytest tests/test_budget_reservation_notifications.py`.
- [ ] 1.3 Extend the existing PostgreSQL listener and bounded broker to validate reservation hints, relay them as an authenticated SSE event, and reconnect only a subscriber that loses a relevant event; cover parsing, redaction, and queue behavior in `pytest tests/test_postgres_run_event_listener.py tests/test_realtime_sse_events.py`.

## 2. Refresh and display the authoritative projection

- [ ] 2.1 Add project-scoped budget-usage state and targeted refresh handling to `RefreshService` for reservation SSE events and EventSource reconnects; cover filtering, refresh, and reconnect behavior in `node --test frontend/tests/budget-reservation-refresh.test.mjs`.
- [ ] 2.2 Show the active Run's persisted reservation status and recorded reserved/consumed values in Trabajo actual, with explicit unavailable states and no inferred costs; cover the view projection in `node --test frontend/tests/budget-reservation-refresh.test.mjs` and compile with `npm --prefix frontend run build`.

## 3. Prove cross-process behavior

- [ ] 3.1 Extend disposable PostgreSQL E2E coverage for stage and same-stage gate notifications and listener recovery in `pytest tests/test_run_transition_postgres_notify_e2e.py`.
- [ ] 3.2 Extend `frontend/e2e/run-event-reconnect.spec.ts` and its isolated fixture to commit reservation create/update operations from a separate process; using the real API, PostgreSQL, authenticated browser, and Playwright, verify the visible reservation projection updates without page reload and reconciles after listener recovery with no duplicate or cross-project state.
- [ ] 3.3 Run the focused Playwright spec with `npm --prefix frontend run test:e2e -- e2e/run-event-reconnect.spec.ts` against the isolated migrated test database; run `uv run ruff check src/minime/db/notifications.py src/minime/db/repository.py src/minime/services/postgres_run_event_listener.py src/minime/services/event_broker.py`; and validate with `openspec validate issue-731-realtime-run-events --strict`.
