## Why

mini me already relays committed Run transitions and human-gate changes from PostgreSQL to authenticated SSE clients, but durable `budget_reservations` updates have no matching cross-process notification path. As a result, the UI can miss scheduler-side budget changes until another event or manual refresh; #731 should close that remaining gap and retain real browser evidence for the complete PostgreSQL → API → SSE → Angular path.

## What Changes

- Extend the existing bounded PostgreSQL notification path to signal committed changes to a Run's budget reservations without carrying monetary or other sensitive reservation details in the notification.
- Relay reservation-change hints from the API listener through the existing authenticated SSE broker; refresh the affected authoritative budget usage projection and show the current Run's reservation status and recorded usage in Trabajo actual.
- Preserve and verify the existing cross-process Run transition and same-stage human-gate behavior, including reconnect and listener-recovery reconciliation.
- Add real PostgreSQL/API/Playwright coverage proving stage, gate, and reservation changes reach the UI without a page reload; verify listener recovery and bounded event behavior.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `pwa-capacity-cards-and-reactive-state`: include committed scheduler-side budget-reservation changes in the existing cross-process SSE and authoritative UI refresh contract.

## Impact

The existing `PostgresBudgetReservationRepository` and PostgreSQL notification helpers, `PostgresRunEventListener`, API lifespan/SSE route, `EventBroker`, Angular `RefreshService` and budget/cost projections, and focused PostgreSQL plus Playwright E2E tests. No new service or durable event store is needed; PostgreSQL remains authoritative and notifications remain bounded, transient refresh hints.
