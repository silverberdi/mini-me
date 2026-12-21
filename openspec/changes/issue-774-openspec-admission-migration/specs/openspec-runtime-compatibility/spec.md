# Spec Delta

## MODIFIED Requirements

### Requirement: Runtime identity is observable per workspace
The system SHALL observe and conserve, per OpenSpec workspace, the effective OpenSpec CLI path/version, the isolated Node runtime path/version used by that CLI, the active agent, and detected official integrations without secrets or sensitive content. The Node runtime used by the mini me application SHALL be reported separately and SHALL NOT be used as evidence that an OpenSpec workspace is compatible.

#### Scenario: Workspace reports isolated runtime identity
- **GIVEN** a project workspace is inspected for OpenSpec capability
- **WHEN** the diagnostic runs
- **THEN** it reports the OpenSpec CLI and isolated Node identities, integration evidence, and any separately observed application runtime without conflating them
- **AND** it does not expose credentials, tokens, or sensitive logs

#### Scenario: Workspace reports compatible runtime
- **GIVEN** a workspace that invokes the CLI OpenSpec
- **WHEN** its runtime identity diagnostic runs
- **THEN** the result includes the effective CLI path/version, isolated Node version, and observed integrations
- **AND** no credentials, tokens, or sensitive logs are exposed

#### Scenario: Legacy or missing OpenSpec runtime is diagnostic only during admission
- **GIVEN** a registered project has an old/missing OpenSpec CLI, old/missing isolated Node runtime, or no integration files
- **WHEN** project admission or read-only catalog observation runs
- **THEN** the project remains registrable/observable with a concrete pending capability reason
- **AND** the project is not presented as ready for an OpenSpec workflow

#### Scenario: OpenSpec workflow refuses an incompatible isolated runtime
- **GIVEN** a Change or operation requires native OpenSpec execution and its isolated runtime does not meet the verified compatibility contract
- **WHEN** the workflow preflight runs
- **THEN** the workflow fails closed with the observed CLI/Node/integration reason
- **AND** no agent invocation, branch mutation, merge, deploy, or ticket run is started

#### Scenario: Workspace does not meet the pinned runtime
- **GIVEN** a workspace whose CLI or isolated Node does not meet the pinned versions
- **WHEN** its compatibility is evaluated for an OpenSpec workflow
- **THEN** the workspace is not compatible with a concrete cause
- **AND** it is not declared ready for that workflow

## ADDED Requirements

### Requirement: Official preparation is explicit, reversible, and reviewable
The system SHALL offer official OpenSpec preparation as an explicit operator decision, use the installed official capability for any preview or setup, preserve incompatible/customized workspace content on conflict, and keep any resulting branch/PR pending until the operator reviews it.

#### Scenario: Preparation is left pending
- **WHEN** the operator chooses to leave official preparation pending
- **THEN** the project retains its existing repository and onboarding state with a visible pending reason
- **AND** no setup write, branch, PR, merge, deploy, agent run, or ticket execution occurs

#### Scenario: Preparation is approved on an isolated candidate
- **WHEN** the operator approves preparation and the official preview/safety checks pass
- **THEN** the system prepares the candidate on a dedicated review branch and records the exact branch/base/head/PR evidence
- **AND** the main branch, active runs, and approved project context remain unchanged until an independently observed merge

#### Scenario: Official preparation detects conflict or has an unknown result
- **WHEN** preview or preparation finds a customization conflict, unsafe binding, or unobservable external result
- **THEN** the existing workspace is preserved and the project remains pending/blocked with the concrete reason
- **AND** the system does not force overwrite, retry an uncertain side effect blindly, or declare compatibility
