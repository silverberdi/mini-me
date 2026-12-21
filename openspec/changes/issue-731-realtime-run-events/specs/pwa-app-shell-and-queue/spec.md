## ADDED Requirements

### Requirement: Every user-visible authoritative state is reactive across the PWA
Every PWA-visible authoritative change SHALL update affected views automatically, regardless of writer. Same-process mutations SHALL use successful responses; cross-process mutations SHALL reach authenticated clients through SSE. Clients SHALL refresh affected projections without reload or blind polling, and reconcile after reconnect or event loss. No visible state SHALL depend only on scheduler cadence. Provider/API usage SHALL refresh independently of the scheduler.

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

#### Scenario: Official agent skills are installed in the machine-wide scope
- **GIVEN** the installed OpenSpec CLI reports Codex or Antigravity skills under the official machine-wide `~/.agents/skills` scope
- **AND** the selected project has a valid OpenSpec configuration
- **WHEN** an operator saves project agent profiles
- **THEN** profile validation recognizes the complete official integration for each selected agent in its effective global scope
- **AND** it does not reject the save merely because the project has no duplicate `.agents/skills` copy
- **AND** an incomplete project-local integration still fails closed rather than being combined with global files

#### Scenario: Provider administration state changes in another process
- **WHEN** a provider/model catalog entry, role binding, or Watchdog setting changes outside the connected browser process
- **THEN** the Administración view reloads the affected authoritative catalog or setting automatically
- **AND** credentials, provider responses, and unrelated open form state are not included in the event or replaced

#### Scenario: MCP connection state changes in another process
- **WHEN** a persisted MCP connection's authorization state, configuration, or discovered capabilities change outside the connected browser process
- **THEN** Conexiones MCP reloads the affected project's authoritative connection projection automatically
- **AND** event payloads contain no credentials, OAuth tokens, or provider-controlled response bodies

#### Scenario: Operational notice state changes in another process
- **WHEN** an operational notice is created or its read state changes outside the connected browser process
- **THEN** the notices list and unread count update automatically
- **AND** unrelated application projections are not refreshed as a substitute

#### Scenario: Operator notification preferences change elsewhere
- **WHEN** the authenticated operator's notification preferences or active device subscription state changes in another tab or process
- **THEN** the affected notification settings view reflects the authoritative state automatically
- **AND** the update does not alter project, Run, or provider configuration views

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
