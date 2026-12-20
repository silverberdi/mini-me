## Context

See `proposal.md` for the remaining behavior gap. Stage and human-gate PostgreSQL notifications, the reconnecting API listener, SSE broker, and a PostgreSQL-backed Playwright reconnection test already exist on the verified base. `PostgresBudgetReservationRepository.save` persists reservations without a notification, `/budget/usage` is authoritative, and `RefreshService` currently refreshes runs but has no budget-usage state or refresh handler. Extend these paths instead of adding another event service or persistence layer.

## Goals / Non-Goals

**Goals:**
- Notify only for committed, material reservation creates or updates.
- Reuse the API's one PostgreSQL listener and authenticated SSE broker.
- Refresh and render the selected project's reservation projection in Trabajo actual from `/budget/usage`.
- Keep notifications small, non-sensitive, and safe to lose through an explicit client reconciliation path.
- Retain the existing real cross-process stage/gate and listener-recovery behavior.

**Non-Goals:**
- Replacing PostgreSQL as the authority or persisting an additional event stream.
- Publishing reservation amounts, token values, provider responses, or human-gate content in SSE payloads.
- Broad dashboard redesign, global periodic polling, or changes to capacity and provider billing policy.

## Decisions

1. **Use transaction-bound notifications from the reservation repository.** Compare persisted material fields on create/update and queue one bounded PostgreSQL notification in the same SQLAlchemy transaction. PostgreSQL delivers it only after commit; rollback naturally suppresses it. Treat identical saves as no-ops. Audit all existing reservation mutation methods to ensure they use this repository path; if a writer bypasses it, route that writer through the repository rather than adding a database trigger or second publication path.

2. **Keep reservation messages separate from Run transition messages.** Add a bounded reservation notification channel and have the existing API listener subscribe to both channels. Validate an exact, small payload containing project, Run, and reservation identifiers, then relay `budget.reservation_changed` over the existing authenticated SSE stream. The event is only an invalidation hint; the API `/budget/usage?project_id=...` response remains authoritative. This avoids weakening the existing Run notification parser or publishing usage details to every SSE client.

3. **Refresh the active project's budget projection on relevant events and SSE reconnect.** Add targeted budget-usage state and refresh logic to the existing `RefreshService`. Ignore notifications for projects not currently selected. When the stream opens or reconnects, refresh the selected project's authoritative budget projection alongside the Run projection before treating it as current. Render the active Run's reservation status and recorded reserve/consumption values in Trabajo actual; label missing or unconfirmed values as unavailable and do not calculate estimates.

4. **Make queue loss recoverable per subscriber.** Extend the existing bounded broker's reconnect-required behavior to reservation-change events. If a subscriber queue is full, close/reconnect only that subscriber so its EventSource `onopen` reconciliation fetches current budget data; keep other subscribers connected. Do not retry or persist notifications in a new queue.

5. **Use isolated real-process tests.** Add focused PostgreSQL tests for create/update, no-op, and rollback notification timing and listener payload validation. Extend the existing `frontend/e2e/run-event-reconnect.spec.ts` flow with an authenticated browser, the real API/SSE endpoint, and a separate fixture process that commits reservation updates to disposable PostgreSQL. Assert visible status/recorded values change without reload and reappear after listener recovery. Keep the existing stage-transition and human-gate browser assertions.

## Risks / Trade-offs

- [Some reservation mutations may use paths outside `save`] → inventory writers before implementation and make the existing repository the single notification boundary.
- [SSE events are broadcast to authenticated clients] → publish only bounded opaque scope identifiers and fetch details through the existing authenticated, authoritative project endpoint.
- [A reconnect can briefly delay UI updates] → retain keepalive/reconnect behavior and prove the selected-project refresh after reconnection; do not add global polling.
- [A budget usage projection can lack confirmed fields] → render only persisted reservation values and explicit unavailable states; never treat reservation estimates as settled provider cost.

## Migration Plan

No schema migration is required. Add an ephemeral PostgreSQL notification channel and a transient SSE event using existing connections. On rollback, remove the listener subscription and front-end event handler; reservation rows and their existing `/budget/usage` API remain unchanged.
