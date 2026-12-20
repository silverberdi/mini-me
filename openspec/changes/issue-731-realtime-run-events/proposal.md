## Why

Issue #731 is about making scheduler-originated state changes visible in Angular in real time across the PostgreSQL, API, and SSE process boundary, without requiring a page reload. The current base already has committed Run-stage and human-gate notifications plus browser reconnection coverage; budget-reservation changes still lack that notification path, so this Change closes the remaining gap and verifies the complete flow together.

## What Changes

- Ensure scheduler-originated Run-stage and same-stage human-gate changes reach authenticated Angular clients through PostgreSQL notifications and SSE, with authoritative refresh after reconnect or listener recovery.
- Extend that same cross-process flow to committed changes in a Run's budget reservations, without putting amounts or sensitive reservation details in notifications.
- Refresh the affected authoritative budget projection and show the active Run's reservation status and recorded usage in Trabajo actual.
- Add real PostgreSQL/API/Playwright coverage proving stage, gate, and reservation changes reach the UI without a page reload, and verify listener recovery and bounded event behavior.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `pwa-capacity-cards-and-reactive-state`: include committed scheduler-side budget-reservation changes in the existing cross-process SSE and authoritative UI refresh contract.

## Impact

The existing `PostgresBudgetReservationRepository` and PostgreSQL notification helpers, `PostgresRunEventListener`, API lifespan/SSE route, `EventBroker`, Angular `RefreshService` and budget/cost projections, and focused PostgreSQL plus Playwright E2E tests. No new service or durable event store is needed; PostgreSQL remains authoritative and notifications remain bounded, transient refresh hints.
