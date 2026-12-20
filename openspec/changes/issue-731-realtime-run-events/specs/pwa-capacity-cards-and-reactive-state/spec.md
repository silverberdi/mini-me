## ADDED Requirements

### Requirement: Committed budget reservation changes reach active UI through SSE
When a scheduler or API process commits a material create or update to a budget reservation, the system SHALL notify the API across process boundaries and cause connected clients observing the affected project to refresh the authoritative budget usage projection without a page reload. Trabajo actual SHALL show the active Run's reservation status and recorded reserved/consumed values from that projection; it SHALL NOT infer or fabricate amounts or usage. Notifications SHALL be transaction-bound and delivered only after commit, SHALL be bounded, and SHALL identify only the affected project and Run/reservation scope needed for refresh; they SHALL NOT contain amounts, token counts, credentials, or other reservation details. No-op saves and rolled-back transactions SHALL NOT produce a client-visible update.

#### Scenario: A committed reservation change refreshes the affected project
- **GIVEN** PostgreSQL, the API, and the browser client run as separate processes
- **AND** an authenticated browser is observing the affected project
- **WHEN** the scheduler commits a reservation creation or an update to its status or consumed usage
- **THEN** the API relays a bounded SSE event identifying the affected project and Run/reservation
- **AND** the browser reloads the authoritative budget usage projection and Trabajo actual displays the committed reservation state and recorded values without reloading the page

#### Scenario: Rollback and no-op reservation writes do not notify
- **WHEN** a reservation change is rolled back or a save does not change persisted reservation state
- **THEN** no budget update is delivered to connected clients

#### Scenario: Reservation notifications recover through reconnect
- **GIVEN** the API PostgreSQL listener is interrupted while a browser remains connected
- **WHEN** the listener reconnects
- **THEN** the browser refreshes the authoritative budget usage projection for its selected project before marking that observation current
- **AND** unrelated SSE subscribers remain connected

#### Scenario: Reservation notifications contain only refresh identity
- **WHEN** a reservation change is relayed to an authenticated SSE client
- **THEN** the event contains only bounded scope identifiers required to select the projection
- **AND** it contains no reservation amount, token count, credential, provider response, or gate text
