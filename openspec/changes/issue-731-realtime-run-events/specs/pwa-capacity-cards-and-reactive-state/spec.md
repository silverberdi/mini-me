## ADDED Requirements

### Requirement: Committed budget reservation changes reach active UI through SSE
Each material budget-reservation create/update committed SHALL emit a bounded transaction-bound notification scoped to its project and Run/reservation. Authenticated SSE clients SHALL reload authoritative budget usage; Trabajo actual SHALL show the active Run's persisted status and recorded reserved/consumed values without estimates. Rollbacks and no-op saves SHALL emit no update. Payloads SHALL omit amounts, tokens, credentials, provider responses, and gate content.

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
