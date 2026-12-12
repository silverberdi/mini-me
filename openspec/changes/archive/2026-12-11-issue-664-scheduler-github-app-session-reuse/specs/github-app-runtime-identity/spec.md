## ADDED Requirements

### Requirement: Scheduler reuses process-local GitHub adapter sessions
The scheduler SHALL use the existing GitHub adapter registry abstraction for project-bound GitHub operations and SHALL keep one registry instance for the lifetime of its process. Consecutive operations for the same project, configured connection, credential fingerprint, and canonical repository SHALL reuse the authenticated adapter session and its installation token while valid. The scheduler SHALL use the configured `tickets` and `git_pr` connections for their respective operations, acquiring a lease before adapter use and releasing it when that use completes. The API and scheduler SHALL each own their process-local registry instance; they SHALL NOT share in-memory objects across processes or create a second scheduler-only cache. `project_app` sessions SHALL remain isolated by project, credential fingerprint, and repository, while `environment_app` sessions SHALL remain separate and repository-bound. Rotation SHALL prevent new acquisitions of retired credentials while allowing existing leases to finish; the retired HTTP client SHALL close after its final lease is released. On graceful shutdown, including a `SIGTERM`/`SIGINT` request or normal command completion, the scheduler SHALL stop starting new cycles, stop new acquisitions, and drain leases before closing remaining HTTP clients. Tokens and private keys SHALL remain volatile and SHALL NOT be persisted or logged.

#### Scenario: Consecutive scheduler cycles reuse a valid project token
- **GIVEN** consecutive scheduler cycles perform GitHub operations for the same project's configured connection and its installation token remains valid
- **WHEN** each cycle acquires the connection through the process-local registry
- **THEN** the later cycle reuses the adapter's cached token without repeating the installation lookup or access-token exchange
- **AND** the cycle uses the configured project GitHub App identity

#### Scenario: Scheduler refreshes an expired project token
- **GIVEN** a scheduler session's installation token is expired or within the refresh window
- **WHEN** the scheduler performs the next authenticated operation for that connection
- **THEN** the session obtains and caches a fresh installation token
- **AND** subsequent scheduler operations reuse it while valid

#### Scenario: Scheduler isolates projects and connection responsibilities
- **GIVEN** two projects use different `project_app` credential references, or one project configures different repositories or credentials for `tickets` and `git_pr`
- **WHEN** the scheduler acquires adapters for those connections
- **THEN** each acquisition resolves to the matching project, credential fingerprint, and canonical repository
- **AND** no project's token or repository identity is used for another connection

#### Scenario: Environment App remains separate from project credentials
- **GIVEN** scheduler operations use both a configured `environment_app` connection and one or more `project_app` connections
- **WHEN** each operation acquires its adapter session
- **THEN** the environment session remains separate from every project session
- **AND** no environment token is reused as a project token or vice versa

#### Scenario: Credential rotation retires a scheduler session safely
- **GIVEN** a scheduler operation holds a lease for a session whose credential fingerprint is no longer configured
- **WHEN** a later scheduler acquisition observes the rotated connection
- **THEN** new work uses the session for the new fingerprint and cannot acquire the retired session
- **AND** the in-flight operation may finish using its existing lease
- **AND** the retired HTTP client closes after that lease is released

#### Scenario: Scheduler signal shutdown drains and closes adapter sessions
- **GIVEN** the scheduler receives a graceful termination signal while it has cached sessions and possibly an active project cycle
- **WHEN** the current cycle finishes and shutdown completes
- **THEN** the registry refuses new acquisitions, waits for active leases to release, and closes all HTTP clients
- **AND** the scheduler stops its wake-up listener
- **AND** no token or private-key material is written to persistent storage or logs

#### Scenario: Termination signal interrupts an idle poll wait
- **GIVEN** the scheduler is waiting for the poll interval because no cycle is active
- **WHEN** it receives `SIGTERM` or `SIGINT`
- **THEN** the wait wakes immediately instead of waiting for the remaining poll interval
- **AND** the scheduler begins its graceful shutdown and closes its process resources
