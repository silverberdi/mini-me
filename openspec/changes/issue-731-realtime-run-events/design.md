## Context

See `proposal.md` and the application-wide requirement in `specs/pwa-app-shell-and-queue/spec.md`. The verified base has a PostgreSQL notification listener, authenticated SSE broker, reactive refresh service, and selected real-process coverage, but the contract is incomplete: projection/event mapping is uneven, and `PostgresBudgetReservationRepository.save` does not notify while `RefreshService` has no budget-usage refresh. Extend the existing paths and map every existing visible projection to its authoritative writer/event; do not treat one scheduler listener or one UI page as the complete solution.

## Goals / Non-Goals

**Goals:**
- Make every user-visible authoritative projection update on the event or successful response that changes it, across all PWA views and writer processes; no projection may depend solely on scheduler cadence.
- Notify only for committed, material changes and refresh only affected projections.
- Reuse the API's one PostgreSQL listener and authenticated SSE broker.
- Refresh the selected project's affected projections, including the reservation projection from `/budget/usage` in Trabajo actual.
- Keep notifications small, non-sensitive, and safe to lose through an explicit client reconciliation path.
- Retain the existing real cross-process stage/gate and listener-recovery behavior.

**Non-Goals:**
- Replacing PostgreSQL as the authority or persisting an additional event stream.
- Publishing reservation amounts, token values, provider responses, or human-gate content in SSE payloads.
- Broad dashboard redesign, global periodic polling, or changes to capacity and provider billing policy.

## Decisions

1. **Inventory visible projections and their authoritative writers.** Map Dashboard graphs and API/provider/model consumption, Trabajo, Trabajo actual, Proyectos, Backlog, and Mejora Continua to API, scheduler, provider-observation, and other persistence writers. Use synchronous mutation responses for the initiating client and scoped events for cross-process changes. Provider usage discovery must have an independent refresh source, so it cannot wait for the orchestration scheduler.

   | Visible projection | Authoritative writer | Immediate update path | Cross-process reconciliation |
   | --- | --- | --- | --- |
   | Run stage, gate, activity and Requests in Trabajo / Trabajo actual / Backlog | API and orchestration repositories | API mutation result plus existing Run/Request SSE events | PostgreSQL Run transition listener; `run.resync` after listener or stream recovery |
   | Project catalog and execution pause in Proyectos / Trabajo | Project API and project repository | API mutation response | `projection.changed:projects` for committed catalog edits, `project.pause_changed` for pause state; full catalog refresh after SSE reconnect |
   | Reservation status, authorized and recorded consumption in Trabajo actual | Budget reservation repository, including the atomic pre-request reservation update | API response when initiated by the current client | Transaction-bound `projection.changed:budget`; fetch `/budget/usage` |
   | Dashboard cost and token series | Budget ledger and telemetry projections | API response or explicit refresh | `projection.changed:budget` refreshes Dashboard projections |
   | Provider quota and capacity observations in Dashboard | External provider observation adapters | Latest successful observation | API lifespan observer emits `quota.update` at the telemetry cache interval, independently of scheduler work |
   | Provider/model catalog, enablement, role bindings, and Watchdog settings in Administración | Provider registry and administrative settings repositories | API mutation response | Scoped `providers` projection event reloads the affected admin catalog/settings without resetting an open form |
   | MCP connection catalog, authorization status, and capabilities in Conexiones MCP | MCP connection service and persisted connection repository | API mutation response | Scoped `mcp_connections` projection event reloads the affected project connection view; payloads contain no credentials or OAuth material |
   | Mejora Continua diagnoses and suggestion status | Watchdog diagnosis repository | API mutation response | Transaction-bound `projection.changed:improvement`; reload feed while retaining its filters |
   | Operational notices and unread count | Operational notice repository and Run outcome publishers | API mutation response | Scoped `notices` event refreshes the notice list and badge across tabs/processes |
   | Operator notification preferences and device subscriptions | Notification preference and push subscription repositories | API mutation response | Scoped `operator_notifications` event refreshes only the notification preference projection |

   Page-local configuration forms keep their mutation response as the immediate source; stream recovery reloads shared catalog, Run, MCP, notice, and notification projections without clearing component-local form values. Provider quota freshness is bounded by the independent API observation interval; external changes become visible after the next successful observation, not before the provider exposes them.

2. **Use transaction-bound notifications for committed backend changes.** Compare persisted material fields on create/update and queue a bounded PostgreSQL notification in the same transaction. PostgreSQL delivers it only after commit; rollback naturally suppresses it. Treat identical saves as no-ops. Route every writer for a projection through one notification boundary; do not add a database trigger or parallel event store.

3. **Use a typed, scoped event contract.** Extend the existing API listener and authenticated SSE broker with event types for provider administration, MCP connections, notices, and operator notification preferences, keeping reservation events separate from Run transition messages. Validate small payloads containing only project and entity scope identifiers. Events are invalidation hints; existing authenticated API projections remain authoritative. MCP/OAuth credentials, provider responses, notice bodies, and human-gate content never appear in SSE payloads.

4. **Refresh only affected projections and reconcile on reconnect.** Extend the existing `RefreshService` event mapping for every visible state family. Refresh the selected project's affected projections on relevant events; on stream open/reconnect or detected event loss, refresh the authoritative visible projections before marking the view current. Render reservation status and recorded reserve/consumption values in Trabajo actual without calculating estimates.

5. **Keep bounded delivery and form stability.** Extend the existing per-subscriber reconnect-required behavior to every event family whose loss could stale a projection. Reconnect only affected subscribers so their EventSource `onopen` reconciliation reloads current state; keep other subscribers connected. Scoped events must not reset unrelated forms or views. Do not retry or persist notifications in a new queue.

6. **Use isolated real-process tests across the view map.** Add focused tests for event mapping, commit/rollback boundaries, and listener validation. Extend real PostgreSQL/API/Playwright E2E coverage with separate writer processes for every PWA route: Dashboard, Trabajo, Trabajo actual, Proyectos, Backlog, Mejora Continua, Administración, and Conexiones MCP, plus global notices and notification preferences. Assert automatic visible updates without reload or a scheduler tick, independent provider-observation freshness, listener/reconnect reconciliation, isolation of unrelated forms/views, and truthful recorded usage.

7. **Honor the installed OpenSpec CLI's official agent integration scope and format.** New project-scoped installation requests `--scope project` when the installed CLI advertises it. Profile validation accepts a complete Codex or Antigravity integration either in the project workspace or in the official machine-wide `~/.agents/skills` directory, and recognizes legacy Antigravity workflow files. It never combines a partial project installation with global files. The same inspector still requires the project's own `openspec/config.yaml` and rejects symlinked or incomplete project-local integrations.

## Risks / Trade-offs

- [Some reservation mutations may use paths outside `save`] → inventory writers before implementation and make the existing repository the single notification boundary.
- [SSE events are broadcast to authenticated clients] → publish only bounded opaque scope identifiers and fetch details through the existing authenticated, authoritative project endpoint.
- [A reconnect can briefly delay UI updates] → retain keepalive/reconnect behavior and prove the selected-project refresh after reconnection; do not add global polling.
- [A budget usage projection can lack confirmed fields] → render only persisted reservation values and explicit unavailable states; never treat reservation estimates as settled provider cost.

## Migration Plan

No schema migration is required. Add an ephemeral PostgreSQL notification channel and a transient SSE event using existing connections. On rollback, remove the listener subscription and front-end event handler; reservation rows and their existing `/budget/usage` API remain unchanged.
