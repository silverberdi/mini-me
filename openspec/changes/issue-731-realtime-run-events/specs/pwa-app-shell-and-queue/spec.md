## ADDED Requirements

### Requirement: Every user-visible authoritative state is reactive across the PWA
Every committed change to authoritative state that affects information displayed by the PWA SHALL be reflected automatically in each affected view, regardless of whether the writer is the API, scheduler, or another process. No user-visible state family SHALL depend exclusively on an orchestration scheduler tick. Same-process operator mutations SHALL update from their successful authoritative response; changes from another process SHALL reach connected clients through the authenticated event stream. The PWA SHALL refresh the relevant authoritative projection without page reload or blind global polling, and SHALL reconcile it after reconnect or detected event loss. This contract applies to every existing view and user-visible state family, including Dashboard graphs and API/provider/model consumption, Mejora Continua, projects and configuration, Requests, Runs and stages, human gates, provider/capacity state, costs, and budget reservations. External provider/API usage observations SHALL reach visible projections through a refresh source independent of the orchestration scheduler.

#### Scenario: Scheduler changes a Run while the operator is viewing it
- **GIVEN** the API, scheduler, and authenticated browser run in separate processes
- **WHEN** the scheduler commits a Run stage, active human-gate, or budget-reservation change
- **THEN** the affected PWA projection updates automatically without a page reload
- **AND** the view displays the authoritative committed state

#### Scenario: An API mutation changes project or Request state
- **WHEN** an authorized project or Request mutation succeeds
- **THEN** the affected visible projection updates from the authoritative response or a scoped event
- **AND** unrelated views and open configuration forms are not reset

#### Scenario: Dashboard metrics and API consumption change
- **WHEN** a new authoritative observation changes a Dashboard graph or consumption/cost for an API, provider, or model
- **THEN** the Dashboard refreshes the affected graph and values automatically
- **AND** discovery of the update does not depend on an orchestration scheduler tick

#### Scenario: Mejora Continua receives a new observation
- **WHEN** a new improvement observation or status changes the Mejora Continua projection
- **THEN** the corresponding view displays the new authoritative observation automatically
- **AND** it does not wait for unrelated scheduler work

#### Scenario: Project state changes
- **WHEN** project configuration or operational state changes
- **THEN** the affected project views update automatically
- **AND** active forms and unrelated views retain their local interaction state

#### Scenario: Any other visible server state changes
- **WHEN** any other user-visible authoritative state changes outside the currently connected browser process
- **THEN** every affected connected view refreshes its scoped projection automatically
- **AND** no unrelated projection is refreshed as a substitute for an event mapping

#### Scenario: A client reconnects after missing changes
- **GIVEN** an authenticated client disconnects or its event subscriber loses a notification
- **WHEN** the event stream reconnects
- **THEN** the client reloads authoritative projections for its selected project and visible views before marking them current
- **AND** it does not rely on periodic global polling to discover the missed change

#### Scenario: No user-visible state remains scheduler-only
- **WHEN** an authoritative user-visible state changes in any application process
- **THEN** the relevant UI projection updates through the same reactive contract without requiring the operator to wait for another scheduler tick, navigate away, or reload manually
