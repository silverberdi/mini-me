## ADDED Requirements

### Requirement: Independent Dashboard and Backlog refresh
The PWA SHALL update Dashboard data from projects, Runs, dashboard overview, and provider quotas as each corresponding response becomes available, without waiting for remote GitHub Request queries. A remote Request failure or delay SHALL NOT prevent successful local data from appearing or being refreshed. The PWA SHALL avoid duplicate in-flight Requests and Run queries for the same project/resource scope during navigation and event-driven refreshes, while keeping the remote ticket source authoritative for Backlog contents and preserving the existing stale/offline and complete-refresh indicators. Cancelling one caller of a shared GET SHALL NOT cancel the observation while another active caller still depends on it; the underlying request SHALL be cancelled when its last subscriber leaves.

#### Scenario: Local Dashboard data appears while GitHub is delayed
- **GIVEN** the local projects, Run, overview, and quota endpoints respond while the selected project's GitHub Request query remains pending
- **WHEN** the Dashboard refreshes
- **THEN** the corresponding local signals update and the charts, meters, and quota cards render without waiting for the Request query
- **AND** the pending or unavailable Request data is not presented as a successful current Backlog observation

#### Scenario: Remote Request failure does not block local refresh
- **GIVEN** the selected project's remote Request query fails
- **WHEN** local Dashboard endpoints return successfully
- **THEN** their data updates independently
- **AND** Backlog continues to identify remote coverage as unavailable or stale rather than empty and current

#### Scenario: Navigation reuses an in-flight Request observation
- **GIVEN** a refresh for a project's remote Requests is still in flight
- **WHEN** Dashboard refresh or navigation to Backlog requests the same project and scope
- **THEN** the PWA does not issue a duplicate concurrent Request query for that scope
- **AND** the resulting observation updates the authoritative Request projection when it completes

#### Scenario: Run refresh does not duplicate the same scope
- **GIVEN** a Run event or navigation causes refreshes for the same selected project and scope
- **WHEN** an equivalent Run query is already in flight
- **THEN** the PWA reuses that observation instead of issuing a duplicate query
- **AND** it preserves distinct project-scoped and global Run projections where both are required

#### Scenario: Cancelling one refresh preserves a shared GET for another caller
- **GIVEN** an event-driven refresh and a full refresh share one in-flight Request query for the same project
- **WHEN** the full refresh is cancelled or superseded
- **THEN** the Request query remains available to the event-driven refresh
- **AND** the underlying network request is cancelled only if no active caller remains

### Requirement: Shared gate presentation follows accepted resumption
After the API accepts a response to a current human gate and the authoritative Run projection confirms that the same Run has resumed, the PWA SHALL remove the resolved gate from shared attention surfaces, including Dashboard and Trabajo actual, without waiting for the resumed stage to finish. A rejected response or a still-pending current gate SHALL remain visible with its current question and options; the PWA SHALL NOT hide a newer gate because an earlier response was accepted.

#### Scenario: Accepted response resumes the same Run
- **GIVEN** an operator submits a valid response for the current gate and the same Run resumes
- **WHEN** the authoritative Run projection reports the resumed state
- **THEN** the resolved gate disappears from Dashboard and Trabajo actual immediately
- **AND** the resumed Run remains visible as active work without waiting for its stage to complete

#### Scenario: Response is rejected or a gate remains pending
- **GIVEN** a gate response is rejected, or the authoritative projection still reports a current human gate
- **WHEN** the UI refreshes after the response attempt
- **THEN** the current gate remains visible and actionable with its current question and options
- **AND** the UI does not substitute or retain a superseded gate
