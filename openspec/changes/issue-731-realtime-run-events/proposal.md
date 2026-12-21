## Why

Issue #731 requires mini me to be reactive across the entire PWA: whenever authoritative, user-visible state changes, every affected view must reflect it automatically, regardless of whether the change came from an operator action, the scheduler, the API, or another process. Existing Run and gate flows already have cross-process SSE support, but that coverage is not a complete application-wide contract and budget-reservation changes still lack the same path.

## What Changes

- Define one application-wide contract mapping each user-visible authoritative state change to the affected PWA projection, independent of which process performed the change.
- Deliver committed cross-process changes through scoped PostgreSQL notifications and authenticated SSE; refresh only the affected authoritative view without page reloads or blind global polling.
- Cover every application view and state family, including Dashboard graphs and API/provider/model consumption, Mejora Continua, projects/configuration, Requests, Runs/stages, human gates, capacity, costs, and budget reservations; keep local operator mutations immediately reflected as well.
- Reconcile authoritative state after SSE reconnect, listener recovery, or a dropped event, without overwriting forms or unrelated views.
- Ensure external provider/API usage observations have a refresh source independent of orchestration scheduler ticks.
- Keep project configuration usable with the current official OpenSpec CLI by recognizing complete Codex and Antigravity skill installations in project or machine-wide scope, while preserving support for legacy Antigravity workflow files.
- Add real cross-process PostgreSQL/API/Playwright evidence that changes are automatically visible in the relevant UI and no state family remains dependent exclusively on scheduler timing.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `pwa-capacity-cards-and-reactive-state`: include committed scheduler-side budget-reservation changes in the existing cross-process SSE and authoritative UI refresh contract.
- `pwa-app-shell-and-queue`: require application-wide reactive propagation and targeted reconciliation for every user-visible authoritative state family across the PWA views.

## Impact

The existing PostgreSQL notification helpers and repositories, API lifespan/SSE route, `EventBroker`, Angular `RefreshService`, project/Request/Run/provider/budget projections, and focused PostgreSQL plus Playwright E2E tests across Dashboard, Trabajo, Trabajo actual, Proyectos, Backlog, and Mejora Continua. PostgreSQL remains authoritative; event messages remain bounded invalidation hints rather than a second state store.
