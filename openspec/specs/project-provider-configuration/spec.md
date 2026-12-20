# project-provider-configuration Specification

## Purpose
Expose only implemented provider capabilities centrally while storing independent ticket and Git/PR connections and authentication choices in each project.

## Requirements

### Requirement: Provider catalog metadata is separate from project connections
The provider catalog SHALL identify provider id, responsibility, implemented/unavailable status, supported operations, required typed fields, and supported authentication methods. It SHALL NOT contain project URLs, organizations, repository names, tokens, private keys, or operative project connections. F2 SHALL offer functional GitHub Issues ticket-source and GitHub Git/PR integrations only; Azure DevOps or another unimplemented provider SHALL be explicitly unavailable and unselectable.

#### Scenario: Read the provider catalog
- **WHEN** an authenticated operator queries the provider catalog
- **THEN** it lists the actual GitHub ticket and Git/PR capabilities and their required fields without exposing any project's connection or secret reference

#### Scenario: Select an unimplemented provider
- **WHEN** a project configuration selects an unavailable provider such as Azure DevOps
- **THEN** validation rejects it before persistence or any external side effect

### Requirement: Ticket-source and Git/PR connections are separate project-scoped values
Each project SHALL configure a ticket-source provider/connection and a Git/PR provider/connection independently, including endpoint/repository/branch as applicable, authentication mode, and safe credential reference. The two connections MAY use different repositories and SHALL NOT inherit a connection from another project. The only reusable connection permitted is an operator's explicit selection of mini me's existing GitHub `.env` credentials.

#### Scenario: Configure distinct GitHub repositories
- **WHEN** an operator configures GitHub Issues in repository A and Git/PR in repository B
- **THEN** each operation uses its own configured repository and connection without substituting one for the other

#### Scenario: Reject a non-remote or mismatched GitHub URL
- **WHEN** a project supplies a local path, `file:` URL, unsupported host/protocol, shorthand instead of a URL, or a URL whose normalized repository differs from the selected GitHub connection
- **THEN** validation rejects it before project persistence or GitHub/filesystem side effects

#### Scenario: Select shared environment credentials explicitly
- **WHEN** a project selects the existing GitHub `.env` credential mode
- **THEN** GitHub operations for that project use that shared installation identity only because of the explicit selection

#### Scenario: Use project-owned GitHub App credentials
- **WHEN** an authenticated operator creates or edits a project and supplies its supported GitHub App/installation identifiers and private key through the protected API input or hidden CLI prompt
- **THEN** mini me validates the values, writes the key to host-controlled protected storage outside Git/PostgreSQL, stores only a project-scoped opaque reference and non-secret identifiers, and verifies the App installation and repository permissions using only that project's credential bundle

#### Scenario: Fail closed on invalid credentials or insufficient permissions
- **WHEN** the selected App/key/repository identity is invalid, unobservable, or lacks a required read/write/branch/push/PR permission
- **THEN** the connection is reported blocked with an actionable reason, no substitute credential is tried, and no protected mutation is attempted

### Requirement: Credential values remain outside project persistence and external output
Authenticated project create/edit SHALL accept project-owned GitHub App credentials without requiring the operator to place a file on the server. The service SHALL write private-key bytes to host-controlled storage outside Git and PostgreSQL, using a server-generated opaque project-scoped reference, restrictive permissions, and atomic replacement; the project SHALL persist only authentication mode, non-secret identifiers, and that reference. Private-key bytes and installation tokens SHALL remain outside PostgreSQL, Git, ZIP content, agent input, API/CLI output, PRs, and logs. Client input SHALL NOT select a filesystem path; the stored reference SHALL resolve only within the configured host secret root and SHALL reject symlinks, traversal, and insecure file permissions. The existing GitHub App method and explicit shared `.env` choice remain supported; PAT and a universal vault are out of scope.

#### Scenario: Update credentials without losing the working credential
- **WHEN** an authorized operator replaces a project's GitHub App key and the new value fails validation or secure storage
- **THEN** the prior credential reference remains active, the new key is not exposed, and no repository mutation is attempted

#### Scenario: Credentials never appear in serialized surfaces
- **WHEN** a project is read, an error is logged, or an agent dispatch is prepared
- **THEN** secret bytes/tokens and sensitive credential contents are absent while authentication mode and a non-sensitive validation status remain observable

#### Scenario: Secret path escapes configured root
- **WHEN** a stored project-scoped credential reference resolves outside the trusted secret root or through a symlink
- **THEN** validation fails before reading the key or invoking GitHub

### Requirement: Remote ticket source is authoritative without local ticket duplication
The ticket provider contract SHALL support listing, reading, creating, commenting on, and closing remote tickets required by the rector; GitHub Issues SHALL implement these operations in F2. F2 SHALL NOT select the oldest ticket or execute its OpenSpec lifecycle. Project configuration SHALL NOT use `backlog_path` or create a local PostgreSQL ticket queue.

#### Scenario: Configure GitHub Issues without a local backlog
- **WHEN** a project is created with GitHub Issues as its ticket source
- **THEN** the remote repository/connection is stored and verified and no ticket/backlog row is created in PostgreSQL

#### Scenario: Use GitHub Issue source operations
- **WHEN** an authorized caller uses the configured ticket-source contract to list/read/create/comment/close an Issue
- **THEN** the operation addresses the configured remote repository using that project's selected credential and returns a verified external result without writing a local ticket copy

#### Scenario: F2 does not select or execute a ticket
- **WHEN** a project is created or activated in F2
- **THEN** no Issue is selected for implementation and no agent OpenSpec lifecycle starts


### Requirement: Administrative model catalog is separate from project connections
The provider catalog SHALL expose provider and harness metadata and model capabilities without containing project URLs, repositories, tokens, private keys, or credential contents. Project connection validation SHALL consume catalog diagnostics but SHALL preserve independent ticket-source and Git/PR connection boundaries.

#### Scenario: Catalog response contains no project secret
- **WHEN** an authenticated operator reads the administrative provider catalog
- **THEN** provider, harness, model, capability, and diagnostic metadata are returned while project connection and credential values are absent

#### Scenario: Unverified provider cannot be assigned
- **WHEN** a project profile selects a provider or harness whose catalog diagnostic is unavailable or blocked
- **THEN** validation rejects the profile before dispatch and reports the required diagnostic

### Requirement: Provider-model assignments are durable and concurrency-safe
Custom model creation or editing SHALL be transactional, idempotent by canonical provider/harness/model identity, and protected against stale updates. It SHALL not alter ticket-source or Git/PR connections and SHALL preserve an auditable origin for the resulting entry.

#### Scenario: Duplicate custom model submission
- **WHEN** the same canonical custom model is submitted twice
- **THEN** the second operation returns the persisted identity without creating a duplicate registry row

#### Scenario: Stale custom model update
- **WHEN** an edit uses an obsolete version of a registry entry
- **THEN** the update is rejected without overwriting the current model or project connection

### Requirement: Stage-compatible primary profile validation
The system SHALL accept a thinking or execution profile when its configured integration and effective model are verified as available, authorized, and capable of that stage, without requiring the integration or model to appear in a fixed vendor allowlist. The fallback role SHALL remain distinct from primary role assignments. The system SHALL reject incompatible profiles on save with a stage-specific reason.

#### Scenario: OpenCode model is a valid primary
- **GIVEN** an authorized OpenCode integration exposes MiniMax M4 through OpenRouter and its verified capabilities include the configured stage
- **WHEN** an operator saves it as the thinking or execution primary
- **THEN** the profile is accepted without adding OpenRouter or MiniMax to a policy allowlist

#### Scenario: API catalog entry lacks execution capability
- **GIVEN** a model appears in the catalog but its integration has no verified tools or editing capability for Apply
- **WHEN** the model is saved as the execution primary
- **THEN** the profile is rejected with the missing execution capability identified

#### Scenario: Valid Codex and Antigravity profiles remain accepted
- **GIVEN** an existing Codex or Antigravity profile is authorized and verified for its configured stage
- **WHEN** the profile is saved
- **THEN** it remains valid with the same effective role and behavior

#### Scenario: Second compatible model uses the same policy
- **GIVEN** the same authorized integration exposes a second distinct model with verified capability for the configured stage
- **WHEN** the operator configures and runs the model in an isolated candidate
- **THEN** it is evaluated by the same eligibility policy and completes without a model-name exception or policy-code change
