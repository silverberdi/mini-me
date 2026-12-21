# Spec Delta

## MODIFIED Requirements

### Requirement: Required project policy
Project registration SHALL capture project type, immutable canonical repository identity, main branch, separate provider connections, four compatible agent-role profiles, finite execution policy, and truthful onboarding/lifecycle status. It SHALL NOT require compatible OpenSpec/Node merely to persist a Brownfield project; OpenSpec capability remains a separate prerequisite for workflows that invoke it.

#### Scenario: Brownfield project with legacy or absent OpenSpec is registered
- **WHEN** an authenticated operator submits valid Brownfield repository, branch, provider, and role configuration while the repository has no OpenSpec integration or reports an old/missing OpenSpec or isolated Node runtime
- **THEN** the project is persisted with truthful configured/onboarding status and is returned by the project API
- **AND** no OpenSpec workflow, agent run, merge, deploy, or ticket execution starts

#### Scenario: Default the main branch when omitted
- **WHEN** an authenticated registration request omits the optional main-branch name
- **THEN** mini me uses `main` and continues normal repository identity and branch-existence validation

#### Scenario: Greenfield ZIP is missing or invalid
- **WHEN** Greenfield registration omits a valid ZIP
- **THEN** registration fails before project persistence or any external mutation

#### Scenario: GitHub App repository grants missing at registration
- **WHEN** an authenticated registration request specifies a remote repository where the GitHub App installation lacks necessary repository grants
- **THEN** registration fails closed before persistence and surfaces the exact grant deficiency to the operator

#### Scenario: Managed repository binding and canonical skills provisioned at creation
- **WHEN** project registration completes its repository and configuration validation successfully
- **THEN** the managed repository binding and required canonical skills are established according to the selected onboarding path
- **AND** the project is created in `PAUSED` status with truthful onboarding/capability state

#### Scenario: Invalid project configuration is still rejected
- **WHEN** a registration request omits required project identity/provider/profile data or fails repository safety validation
- **THEN** validation rejects it structurally before persistence or protected mutation
- **AND** the rejection is not weakened by the OpenSpec admission tolerance

#### Scenario: Required project configuration is incomplete
- **WHEN** a registration request omits type, repository, provider connection, or a required compatible role profile, or supplies an invalid branch name
- **THEN** validation rejects it structurally and the project is not executable or prepared

#### Scenario: Required project policy is incomplete
- **GIVEN** a project registration request missing a required configuration field
- **WHEN** registration is validated
- **THEN** the project is not considered executable or prepared
- **AND** the missing field is reported structurally

#### Scenario: Brownfield configuration is saved
- **WHEN** a Brownfield project has valid required configuration
- **THEN** it is saved as configured only, with no Greenfield bootstrap or adaptation

#### Scenario: OpenSpec capability is unavailable after registration
- **WHEN** a registered project requests an operation that requires a native OpenSpec workflow and its isolated runtime or integration is absent/incompatible
- **THEN** that operation is blocked with the concrete capability reason
- **AND** read-only project listing, detail, and configuration state remain available

### Requirement: Project type, repository configuration, and lifecycle
Every project SHALL have immutable identity, explicit type, a main branch, and separate truthful onboarding, lifecycle, and OpenSpec-readiness status. New projects SHALL start `PAUSED`; activation SHALL NOT start work, OpenSpec, or a scheduler.

#### Scenario: Brownfield configuration remains usable while OpenSpec preparation is pending
- **WHEN** an operator registers a valid Brownfield project whose official OpenSpec preparation has not been approved or completed
- **THEN** the project remains visible with a pending/configured preparation reason and its lifecycle remains independently controlled
- **AND** activation does not dispatch an agent, process a ticket, invoke OpenSpec, or enable a scheduler

#### Scenario: Configure Brownfield without adapting it
- **WHEN** an authenticated operator registers a Brownfield project with valid repository and configuration but no ZIP
- **THEN** the project is saved as `CONFIGURED`, is not reported `PREPARED`, and no clone/import/bootstrap/adaptation is run

#### Scenario: Register a Greenfield project with a valid context package
- **WHEN** an authenticated operator submits a valid project type, project id, repository URL, optional branch, provider/agent configurations, permissions, and ZIP package
- **THEN** mini me validates them before persisting one project and begins the durable onboarding operation without changing the main branch

#### Scenario: Reject Greenfield creation without a valid ZIP
- **WHEN** Greenfield registration has no valid ZIP
- **THEN** the request is rejected before a project or onboarding record is committed and before Git, agent, or GitHub mutation

#### Scenario: Edit configuration without changing bound identity
- **WHEN** an operator edits a project's display/configuration/profile or authorized base-branch setting
- **THEN** the immutable project id and canonical repository identity remain bound, and any branch/binding change is validated before it becomes effective

#### Scenario: Pause and reactivate a project
- **WHEN** an operator pauses then activates an existing project through API or CLI
- **THEN** the lifecycle state changes observably, paused projects reject new work, and activation does not dispatch an agent, process a ticket, or enable a scheduler

#### Scenario: List or retrieve projects
- **WHEN** an authenticated operator lists projects or retrieves one by id
- **THEN** the same canonical project configuration and truthful onboarding/lifecycle/capability states are returned without secret values

#### Scenario: Operator requests official preparation
- **WHEN** an operator chooses the official preparation action for a registered project
- **THEN** the UI/API presents the native preparation summary with explicit operator choices to approve or leave pending
- **AND** leaving it pending preserves the project and performs no branch, PR, merge, deploy, or run action

#### Scenario: Approved preparation is reviewable but not merged
- **WHEN** the operator approves official preparation and the required repository safety checks pass
- **THEN** preparation may create a dedicated review branch and candidate PR with observable identity
- **AND** mini me does not merge that PR, deploy, start ticket execution, or claim prepared state from PR creation alone
