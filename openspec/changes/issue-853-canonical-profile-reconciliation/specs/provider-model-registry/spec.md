# Spec Delta — provider-model-registry

## ADDED Requirements

### Requirement: Unambiguous historical profile reconciliation
The system SHALL reconcile persisted role profiles that omit `provider_id`, `harness_id`, or `route` when their canonical identity can be resolved unambiguously from the authorized registry and harness classification, preserving the selected model, role, effort, and provider without enabling disabled models or altering other projects. Ambiguous, disabled, or invalid identities SHALL raise an actionable role-specific error without silent substitution.

#### Scenario: Reconcile historical OpenCode namespaced profiles across roles
- **GIVEN** a project profile set where `thinking` and `execution` use native Codex, `independent_review` uses OpenCode `openrouter/deepseek/deepseek-r1-0528` without canonical fields, and `fallback` uses OpenCode `deepseek/deepseek-flash` without canonical fields
- **WHEN** the runtime initializes the runner with the authorized provider catalog containing enabled available entries for those routes
- **THEN** the resolver identifies `(openrouter, opencode, openrouter/deepseek/deepseek-r1-0528, route=openrouter)` and `(deepseek, opencode, deepseek/deepseek-flash, route=deepseek_direct)` without conflating provider and harness

#### Scenario: Reject disabled or absent historical profile without substitution
- **WHEN** a historical profile references a model that is disabled or absent from the authorized catalog, or whose identity is ambiguous
- **THEN** resolution fails closed with an error naming the affected role and exact cause, without substituting another model or enabling the disabled entry

### Requirement: Uniform four-role resolution without fabricated evidence
The system SHALL resolve enabled catalog models across all four contract roles (`thinking`, `execution`, `independent_review`, `fallback`) using each role's canonical capability contract and observed route/account/operation evidence. Discovered harness entries SHALL record only genuinely observed route, operation, and account evidence without fabricating metadata, while strict account/operation mismatches SHALL continue to be rejected.

#### Scenario: Discovered OpenCode route preserves observed evidence and rejects mismatches
- **GIVEN** an OpenCode route discovered in the catalog with `is_enabled=true` and `discovery_status="available"`
- **WHEN** the profile declares an account fingerprint or required native operations that conflict with the catalog entry
- **THEN** resolution rejects the profile with the specific account or native-operation mismatch

#### Scenario: Newly enabled model on a supported integration works across all four roles
- **WHEN** an operator enables an additional model in an already-supported OpenCode, OpenRouter, or DeepSeek integration
- **THEN** the same canonical resolution path accepts that model in `thinking`, `execution`, `independent_review`, and `fallback` without model-specific code changes
