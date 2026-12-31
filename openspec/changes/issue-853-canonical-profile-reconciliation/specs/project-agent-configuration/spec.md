# Spec Delta — project-agent-configuration

## ADDED Requirements

### Requirement: Native integrations preserved unconditionally across all four roles
The system SHALL preserve native `codex` and `antigravity` integrations in `thinking`, `execution`, `independent_review`, and `fallback` using their native catalog/CLI identity, model, effort, and native route by default, without requiring or conditioning them on entries in the external provider-model registry.

#### Scenario: Native Codex or Antigravity profile initializes in any role
- **GIVEN** a project configures native `codex` or `antigravity` with a valid native model and effort for any of the four roles
- **WHEN** the project profile is validated, saved, reloaded, and initialized by the runner
- **THEN** its native provider, harness, model, effort, and role semantics are preserved independently of external provider registry rows

### Requirement: Operator role-combination rules without artificial restrictions
The system SHALL allow any model exposed in Project Administration to be selected, persisted, reloaded, and resolved in any of the four roles provided its integration supports the role's capabilities. The only combination restrictions SHALL be that `independent_review` differs from the substantive author/executor and `fallback` differs from `execution`; `thinking` MAY match `execution`, and no additional provider, harness, or model-family restrictions SHALL be imposed.

#### Scenario: Thinking matches execution while reviewer and fallback remain distinct
- **GIVEN** an operator selects the same verified model for `thinking` and `execution`, a distinct verified model for `independent_review`, and a distinct verified model for `fallback`
- **WHEN** the project profiles are saved, reloaded, and resolved
- **THEN** the exact operator selections are preserved and accepted without silent blocks or hidden provider exclusions

#### Scenario: Reject fallback identical to execution
- **WHEN** an operator selects the same effective model identity for `fallback` and `execution`
- **THEN** validation rejects the combination with a clear role-specific reason before persistence or dispatch

### Requirement: Actionable admission failure on invalid profiles
The system SHALL validate project role profiles before accepting or persisting a run on `POST /api/v1/projects/{project_id}/requests/run` and in the scheduler dispatch path, surfacing the affected role and exact reason when any profile is invalid, disabled, or unresolvable, and persisting a single run without duplicates when valid.

#### Scenario: Valid mixed profiles materialize run admission without duplicates
- **GIVEN** an eligible project with valid native and catalog-enabled mixed profiles and an available primary profile
- **WHEN** a run is requested through `POST /api/v1/projects/{project_id}/requests/run` or the scheduler
- **THEN** a single run creation persists and advances with the primary profile selected, leaving fallback strictly under the existing recovery contract

#### Scenario: Invalid profile reports role and exact reason on admission
- **GIVEN** a project with an invalid, disabled, or absent role profile
- **WHEN** a run is requested through `POST /api/v1/projects/{project_id}/requests/run` or the scheduler
- **THEN** the system rejects or surfaces the failure with the exact affected role and cause without accepting a silent no-op or inventing success events

### Requirement: Uncached live model selection across all four project roles
The system SHALL reload the fresh model catalog when opening project creation or edition modals and upon provider/model updates without stale TTL caching, ensuring every enabled available model (such as OpenRouter MiMo) appears identically across all four role selectors without duplicate alias entries or silent replacement of persisted selections.

#### Scenario: Newly enabled model appears immediately in all four selectors without page reload
- **WHEN** an operator enables or refreshes a model in Administration and opens project creation or edition
- **THEN** all four role selectors reflect the updated enabled available models immediately without requiring a TTL expiration or server restart
