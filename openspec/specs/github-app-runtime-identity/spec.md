# github-app-runtime-identity Specification

## Purpose
Establishes the configured GitHub App as the canonical runtime identity for GitHub API and Git push operations, managing ephemeral in-memory installation tokens with strict credential protection and zero fallback to operator personal authentication.

## Requirements

### Requirement: Canonical GitHub App authentication
The system SHALL authenticate to GitHub using the configured GitHub App ID, installation ID, and private key, generating short-lived RS256 JSON Web Tokens (JWT) to obtain installation access tokens from the GitHub REST API, and SHALL rely on authoritative remote Issue verification for repository validation without redundant standalone repository queries.

#### Scenario: Valid GitHub App credentials generate installation token
- **GIVEN** valid GitHub App ID, installation ID, and private key path configured in the host environment
- **WHEN** the GitHub adapter initiates an authenticated GitHub API or Git operation
- **THEN** an RS256 JWT is signed with the private key
- **AND** a short-lived installation access token is retrieved from GitHub for the bound installation.

#### Scenario: Missing or invalid App credentials fail closed
- **GIVEN** one or more of App ID, installation ID, or private key path are missing, inaccessible, or invalid
- **WHEN** the system attempts GitHub authentication
- **THEN** the operation fails closed with a structured authorization failure
- **AND** the system does not fall back to personal `gh` CLI credentials or default host git credentials.

#### Scenario: Installation authorization failure fails closed
- **GIVEN** the private key is valid but the installation ID is revoked, mismatched, or unauthorized for the target repository
- **WHEN** the system requests an installation access token or repository operation
- **THEN** the request fails closed with a structured authorization refusal.

### Requirement: Ephemeral in-memory token lifecycle
The system SHALL cache installation tokens strictly in volatile memory respecting token expiration and SHALL NOT persist tokens or private key material to PostgreSQL, Git, configuration files, logs, durable events, or process diagnostics.

#### Scenario: Active token is reused until near expiry
- **GIVEN** a cached installation token exists in memory with valid remaining lifetime
- **WHEN** a subsequent GitHub operation is requested before expiration threshold
- **THEN** the cached token is reused without generating a new JWT or installation token request.

#### Scenario: Expired token is refreshed automatically
- **GIVEN** a cached installation token has expired or is within the refresh window
- **WHEN** a GitHub operation is initiated
- **THEN** a new installation token is requested using the App private key and stored in memory.

#### Scenario: Token is never persisted or logged
- **GIVEN** GitHub authentication and API operations occur during execution
- **WHEN** operational logs, exceptions, process diagnostics, database transactions, or durable events are recorded
- **THEN** installation access tokens and private key contents are completely redacted.

### Requirement: Secret-safe Git push authorization
The system SHALL authenticate runtime Git push and remote inspection operations using ephemeral GitHub App installation authorization bound to the registered repository and exact candidate SHA without writing credentials to repository Git config or persistent remotes, and SHALL strip inherited Git diagnostic and trace environment variables before launching authenticated Git subprocesses.

#### Scenario: Git push authenticates via ephemeral App credentials
- **GIVEN** a candidate is frozen, audited, and ready for branch push
- **WHEN** the GitHub adapter executes a git push to the registered remote
- **THEN** authentication is injected ephemerally for the subprocess invocation
- **AND** only the exact candidate SHA is pushed to the bound branch.

#### Scenario: Inherited Git trace variables stripped before authenticated Git execution
- **GIVEN** ambient Git trace environment variables (`GIT_TRACE`, `GIT_TRACE_PACKET`, `GIT_TRACE_CURL`, `GIT_CURL_VERBOSE`, `GIT_TRANSPORT_TRACE`) are set in the runtime environment
- **WHEN** authenticated Git subprocesses (e.g. `push`, `ls-remote`) are executed
- **THEN** the adapter SHALL purge all trace variables from the subprocess environment before execution
- **AND** HTTP Authorization headers containing token material cannot be dumped to trace streams.

#### Scenario: Git push does not persist secrets to Git remotes or config
- **GIVEN** a git push operation completes, fails, or is interrupted
- **WHEN** `.git/config`, persistent remotes, or process diagnostics are inspected
- **THEN** no installation token or secret material is persisted in the repository or worktree.

### Requirement: Strict identity isolation from personal credentials
The system SHALL NOT use or fall back to the operator's personal `gh` session or ambient personal git credentials for runtime orchestration operations.

#### Scenario: Personal gh authentication is present but ignored
- **GIVEN** the host environment has an active `gh` CLI login for a personal GitHub account
- **WHEN** mini me evaluates readiness, validates issues, looks up PRs, creates PRs, or pushes branches
- **THEN** all operations execute exclusively under the GitHub App installation identity.

#### Scenario: App authentication failure does not fall back
- **GIVEN** GitHub App authentication fails or is unconfigured
- **AND** the operator's personal `gh` CLI session is valid and authenticated
- **WHEN** a GitHub operation is attempted
- **THEN** the operation fails closed and does not attempt execution under the personal account.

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
