# Spec Delta — project-agent-configuration

## ADDED Requirements

### Requirement: Native integrations preserved across all four roles
The system SHALL preserve native `codex` and `antigravity` integrations in `thinking`, `execution`, `independent_review`, and `fallback` using their native catalog identity, model, effort, and native route without requiring artificial rows in the external provider-model registry.

#### Scenario: Native Codex or Antigravity profile initializes in any role
- **GIVEN** a project configures native `codex` or `antigravity` with a valid native model and effort for any of the four roles
- **WHEN** the project profile is validated, saved, reloaded, and initialized by the runner
- **THEN** its native provider, harness, model, effort, and role semantics are preserved without demanding an external registry row

### Requirement: Actionable admission failure on invalid profiles
The system SHALL validate project role profiles before accepting or persisting a run and SHALL surface the affected role and exact reason when any profile is invalid, disabled, or unresolvable, instead of accepting the request without an observable run or event.

#### Scenario: Valid mixed profiles materialize run admission
- **GIVEN** an eligible project with valid native and catalog-enabled mixed profiles and an available primary profile
- **WHEN** a run is requested through the scheduler or normal backlog action
- **THEN** run creation persists and advances with the primary profile selected, leaving fallback strictly under the existing recovery contract

#### Scenario: Invalid profile reports role and exact reason
- **GIVEN** a project with an invalid, disabled, or absent role profile
- **WHEN** a run is requested through the normal admission path
- **THEN** the system rejects or surfaces the failure with the exact affected role and cause without inventing success events or silent fallbacks
