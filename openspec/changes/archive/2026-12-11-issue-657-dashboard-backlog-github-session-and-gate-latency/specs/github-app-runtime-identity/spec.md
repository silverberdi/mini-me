## ADDED Requirements

### Requirement: Shared API adapter sessions preserve token reuse and project isolation
Within one API process, project-bound GitHub operations SHALL use the configured connection for their responsibility and SHALL reuse a repository-bound authenticated adapter session for the same project, credential fingerprint, and canonical repository identity while the installation token remains valid. An `environment_app` session SHALL be separately keyed by project and canonical repository identity. Each operation SHALL acquire and release a registry lease for the adapter; request handlers SHALL NOT use unleased registry entries. A retired session SHALL remain usable only by already-acquired leases and its HTTP client SHALL close after the last lease is released. The credential fingerprint SHALL identify a credential version without exposing its private-key material. Sessions for different projects, credential fingerprints, or repositories SHALL remain isolated; an `environment_app` session SHALL remain separate from project sessions. Tokens and private-key material SHALL remain volatile and secret-safe under the existing GitHub App authentication requirements.

#### Scenario: Consecutive project requests reuse a valid installation token
- **GIVEN** two API requests use the same project's configured `project_app` connection and its installation token remains valid
- **WHEN** both requests perform authenticated GitHub operations for that project
- **THEN** the second operation reuses the cached token without another installation lookup or token exchange
- **AND** both operations retain the configured project GitHub App identity

#### Scenario: Expired project token is refreshed in the shared session
- **GIVEN** the project's cached installation token is expired or near expiry
- **WHEN** an API request performs an authenticated GitHub operation
- **THEN** that project's session obtains and caches a refreshed installation token
- **AND** subsequent requests reuse it while it remains valid

#### Scenario: Credential rotation uses the new fingerprint
- **GIVEN** a project connection is updated to a different credential version
- **WHEN** API requests use those project connections
- **THEN** the new credential fingerprint resolves to a session using the new credentials
- **AND** an installation token cached for the prior fingerprint is not used for the new connection

#### Scenario: Rotation retires an in-flight session safely
- **GIVEN** a GitHub operation is already using a project's adapter when its credential fingerprint stops being referenced by either configured connection
- **WHEN** a subsequent operation resolves that project connection
- **THEN** the subsequent operation uses the new active fingerprint and cannot acquire the retired adapter
- **AND** the in-flight operation may finish with its already-acquired adapter
- **AND** the retired adapter's HTTP client closes only after its in-flight operations finish

#### Scenario: Distinct projects and environment credentials remain isolated
- **GIVEN** two projects use `project_app` connections and the API also has an `environment_app` connection
- **WHEN** requests use those three configured connections
- **THEN** each project session is scoped to its project and credential fingerprint
- **AND** neither project reuses the other project's token or the environment token

#### Scenario: Connections sharing credentials but using different repositories remain bound
- **GIVEN** a project's ticket and Git/PR connections share one credential reference but configure different repositories, or two `environment_app` connections configure different repositories
- **WHEN** an operation acquires an adapter for each configured connection
- **THEN** each repository resolves to a session bound to that canonical repository
- **AND** calls without an explicit repository cannot inherit another connection's repository identity
