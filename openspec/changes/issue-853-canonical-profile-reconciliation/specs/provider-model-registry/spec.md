# Spec Delta — provider-model-registry

## ADDED Requirements

### Requirement: Unambiguous historical profile reconciliation
The system SHALL reconcile persisted role profiles that omit `provider_id`, `harness_id`, or `route` when their canonical identity can be resolved unambiguously from the authorized registry and harness classification, preserving the selected model, role, effort, and provider without enabling disabled models, altering other projects, or bypassing required account/operation guards.

#### Scenario: Reconcile historical OpenCode namespaced profiles across roles
- **GIVEN** a project profile set where `thinking` and `execution` use native Codex, `independent_review` uses OpenCode `openrouter/deepseek/deepseek-r1-0528` without canonical fields, and `fallback` uses OpenCode `deepseek/deepseek-flash` without canonical fields, and the authorized catalog contains enabled available entries with observed route, account, and operation evidence
- **WHEN** the runtime initializes the runner with the authorized provider catalog
- **THEN** the resolver identifies `(openrouter, opencode, openrouter/deepseek/deepseek-r1-0528, route=openrouter)` and `(deepseek, opencode, deepseek/deepseek-flash, route=deepseek_direct)` without conflating provider and harness

#### Scenario: Reject disabled, absent, or unverified historical profile without relaxation
- **WHEN** a historical profile references a model that is disabled, absent from the authorized catalog, ambiguous, or lacks required native operation or account evidence for its effective role
- **THEN** resolution fails closed with an error naming the affected role and exact cause, without substituting another model or relaxing guards

### Requirement: Uniform four-role resolution with genuine observed evidence
The system SHALL resolve enabled catalog models across all four contract roles (`thinking`, `execution`, `independent_review`, `fallback`) generically from catalog and route identity without fixed model lists. Discovered harness entries SHALL record only genuinely observed route, native operation, and account evidence without fabricating metadata, and `fallback` SHALL enforce the capability and native evidence guards of the role it assumes.

#### Scenario: Discovered OpenCode route preserves genuine evidence and rejects mismatches
- **GIVEN** an OpenCode route discovered in the catalog with `is_enabled=true` and `discovery_status="available"`
- **WHEN** the profile declares an account fingerprint or required native operations that conflict with or are absent from the catalog entry
- **THEN** resolution rejects the profile with the specific account or native-operation mismatch

#### Scenario: Newly enabled model on a supported integration works across all four roles
- **WHEN** an operator enables an additional model in an already-supported OpenCode, OpenRouter, or DeepSeek integration with the required verified capabilities
- **THEN** the same canonical resolution path accepts that model in `thinking`, `execution`, `independent_review`, and `fallback` without model-specific code changes

### Requirement: Fresh registry-backed selection catalog and uncached refresh
The system SHALL expose enabled and genuinely available registry models directly in `GET /api/v1/catalogs/agents` without stale TTL caching, while explicit catalog refresh SHALL mark previously discovered models absent from the latest CLI output as `discovery_status="unavailable"` with a clear reason without altering `is_enabled`.

#### Scenario: Models absent from latest harness output become unavailable without losing enablement
- **WHEN** an explicit catalog refresh succeeds for a harness and a previously discovered model is no longer emitted
- **THEN** its registry row keeps `is_enabled` unchanged and updates `discovery_status="unavailable"` with an actionable diagnostic, excluding it from selectable available models

#### Scenario: Server-side account reconciliation on project save without trusting client input
- **WHEN** an operator saves a project profile from Proyectos omitting `account_fingerprint`
- **THEN** the server reconciles `account_fingerprint` exclusively from the authorized catalog entry without trusting client-supplied values or overwriting a mismatched persisted fingerprint
