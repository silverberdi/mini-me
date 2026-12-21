# Spec Delta

## MODIFIED Requirements

### Requirement: Structured readiness evaluation
The system SHALL evaluate readiness with structured unmet reasons, remote Issue verification, and strict Change validation. Project registration/read-only visibility SHALL not fail solely because OpenSpec is old or absent when no OpenSpec workflow is requested.

#### Scenario: Change requiring OpenSpec has incompatible runtime
- **GIVEN** a discovered Change has complete artifacts but its isolated OpenSpec CLI/Node runtime or official integration is missing/incompatible
- **WHEN** readiness is evaluated for an OpenSpec workflow
- **THEN** the Change is NOT_READY with the concrete runtime/integration reason
- **AND** no OpenSpec workflow or agent run is dispatched

#### Scenario: Change is missing a readiness prerequisite
- **GIVEN** a discovered Change lacks a required binding or readiness criterion
- **WHEN** readiness is evaluated
- **THEN** the Change is not marked READY
- **AND** a structured unmet reason identifies the blocking criterion

#### Scenario: Remote Issue existence and ownership are verified
- **GIVEN** a discovered Change has a durable ProjectBinding and bound Issue number
- **WHEN** readiness is evaluated
- **THEN** the system queries the GitHub App runtime adapter to verify the Issue exists in the bound repository
- **AND** readiness is granted only if remote verification succeeds

#### Scenario: Nonexistent or mismatched Issue fails readiness
- **GIVEN** a Change whose bound Issue does not exist remotely or belongs to a different repository
- **WHEN** readiness is evaluated
- **THEN** the Change is marked NOT_READY with a structured unmet reason describing the Issue verification failure

#### Scenario: Project admission does not require OpenSpec readiness
- **GIVEN** a valid Brownfield project has no compatible OpenSpec runtime or integration
- **WHEN** project registration, listing, or detail is evaluated without requesting an OpenSpec workflow
- **THEN** the project remains visible with a truthful pending capability state
- **AND** the project is not rejected merely for lacking OpenSpec readiness

#### Scenario: Strict validation remains required for an OpenSpec Change
- **GIVEN** a discovered Change is being evaluated for native OpenSpec execution
- **WHEN** its artifacts fail `openspec validate --strict --type change`
- **THEN** the Change remains NOT_READY with the exact validation category and diagnostics
- **AND** project admission tolerance does not bypass the strict Change gate

#### Scenario: OpenSpec strict validation fails
- **GIVEN** a discovered Change whose artifacts fail `openspec validate --strict --type change`
- **WHEN** readiness is evaluated
- **THEN** the Change is marked NOT_READY with validation details
- **AND** the reason distinguishes missing, malformed, invalid-capability, and other validation errors

#### Scenario: OpenSpec strict validation passes
- **GIVEN** a discovered Change has artifacts that pass `openspec validate --strict --type change` and all other readiness criteria are met
- **WHEN** readiness is evaluated for native OpenSpec execution
- **THEN** the Change is marked READY

#### Scenario: Artifact completeness is independent from strict validation
- **GIVEN** a Change is missing a required planning artifact
- **WHEN** readiness is evaluated
- **THEN** the existing artifact-completeness gate blocks readiness
- **AND** the canonical strict-validation result is reported truthfully without an artificial override
