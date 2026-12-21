## 1. Map application state to reactive projections

- [x] 1.1 Complete the writer census for all PWA routes and global state, including Administración, Conexiones MCP, operational notices, and operator notification preferences; verify each state family has an immediate mutation path or an independent cross-process source.
- [x] 1.2 Define and test the scoped event-to-projection map for every route and global state family, proving no visible state depends only on scheduler cadence with `node --test frontend/tests/application-wide-reactivity.test.mjs`.

## 2. Deliver committed changes across processes

- [ ] 2.1 Route committed provider administration, operator settings, and notice changes through bounded transaction-bound notifications; prove commit-only delivery and rollback/no-op suppression in `pytest tests/test_provider_model_admin_api.py tests/test_watchdog_repository.py tests/test_operational_notices.py tests/test_projection_notification_transactions_postgres_e2e.py`.
- [x] 2.2 Extend the existing listener and authenticated SSE broker to validate and relay every scoped event family, including MCP connection changes; prove malformed payload rejection and per-subscriber recovery in `pytest tests/test_postgres_run_event_listener.py tests/test_realtime_sse_events.py tests/test_mcp_events.py`.
- [x] 2.3 Add reservation-change notifications through `PostgresBudgetReservationRepository`; prove create, material update, rollback, and no-op behavior in `pytest tests/test_budget_reservation_notifications.py`.
- [ ] 2.4 Bridge persisted MCP connection lifecycle changes into scoped SSE invalidations without credential data; prove the API and a separate writer process deliver only safe connection identity in `pytest tests/test_mcp_events.py tests/test_mcp_connections.py`.
- [x] 2.5 Match current OpenSpec CLI scope and integration formats for Codex and Antigravity: request project scope when supported, accept a complete official machine-wide skill installation during profile validation, and reject partial workspace files; cover legacy workflow and current skill formats in `pytest tests/test_openspec_project_setup.py tests/test_project_catalog_service.py` (27 passed, 20 Dec 2026).

## 3. Keep all PWA views current

- [x] 3.1 Implement targeted event-to-projection refresh for every mapped state family and reconcile all visible projections on EventSource open/reconnect; cover mapping and view isolation in `node --test frontend/tests/application-wide-reactivity.test.mjs frontend/tests/budget-reservation-refresh.test.mjs`.
- [x] 3.2 Show the authoritative active Run reservation status and recorded values in Trabajo actual without estimated costs; cover the projection in `node --test frontend/tests/budget-reservation-refresh.test.mjs`.
- [ ] 3.3 Verify Dashboard, Trabajo, Trabajo actual, Proyectos, Backlog, Mejora Continua, Administración, Conexiones MCP, notices, and notification preferences update only affected data without resetting unrelated forms or using blind global polling in `node --test frontend/tests/application-wide-reactivity.test.mjs frontend/tests/budget-reservation-refresh.test.mjs frontend/tests/pwa-reactive-components.test.mjs`; compile with `npm --prefix frontend run build`.
- [ ] 3.4 Verify Proyectos profile edits accept effective official Codex and Antigravity installs from supported CLI scopes and keep displaying a clear fail-closed error for incomplete local installs; cover the project edit path with a focused API/UI check.

## 4. Prove end-to-end reactivity

- [x] 4.1 Extend PostgreSQL E2E tests for committed stage/gate notifications, reservation changes, rollback behavior, and listener recovery in `pytest tests/test_run_transition_postgres_notify_e2e.py tests/test_budget_reservation_notifications.py`.
- [ ] 4.2 Extend real multi-process Playwright coverage with provider administration, MCP connection, notice, and notification preference writers; assert every route's affected projection updates without reload, scheduler ticks, or unrelated form resets.
- [ ] 4.3 Run focused browser specs with `npm --prefix frontend run test:e2e -- e2e/application-wide-state-reactivity.spec.ts e2e/application-wide-reactivity.spec.ts e2e/run-event-reconnect.spec.ts`, run the PostgreSQL tests listed in tasks 2.1, 2.2, and 2.4, run `uv run ruff check` on touched Python files, and validate with `openspec validate issue-731-realtime-run-events --strict`.
