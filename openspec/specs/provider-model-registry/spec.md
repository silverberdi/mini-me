# provider-model-registry Specification

## Purpose
Proporciona un catálogo administrativo persistente y verificable de proveedores, harnesses y modelos disponibles, descubiertos o personalizados, para configurar roles sin depender de literales de código.

## Requirements

### Requirement: Persistent provider-model registry
The system SHALL persist provider, harness, model, canonical identifier, origin, maximum context, capabilities, discovery status, and diagnostic timestamp in `provider_model_registry`. It SHALL distinguish discovered, static-compatible, and operator-defined entries and SHALL NOT persist secret values.

#### Scenario: Persist a discovered model
- **WHEN** an authorized refresh observes a model from a configured harness
- **THEN** the registry upserts the canonical model identity and observable capabilities without creating duplicate entries

#### Scenario: Preserve direct and OpenCode namespaces
- **WHEN** the catalog contains a direct DeepSeek model and an OpenCode namespaced DeepSeek model
- **THEN** the entries remain distinct and their provider/harness routes are not conflated

### Requirement: Non-destructive catalog discovery
The system SHALL provide an authorized, bounded, idempotent refresh that introspects each configured supported CLI using read-only commands, records invocation outcome and diagnostics, and SHALL fail closed for timeout, unavailable CLI, malformed output, or unauthorized command.

#### Scenario: Refresh configured CLIs
- **WHEN** the operator requests a catalog refresh for a project with OpenCode and Ollama harnesses
- **THEN** the system invokes only the supported read-only introspection commands, persists successful observations, and reports each failure separately

#### Scenario: Discovery command is unavailable
- **WHEN** a configured CLI is missing or returns an ambiguous result
- **THEN** no model is marked available from that CLI and the diagnostic exposes the failure without substituting a hardcoded success

### Requirement: Administrative catalog and custom models API
The system SHALL expose authenticated `GET /api/v1/admin/providers/catalog` returning providers, harnesses, static, discovered, and custom models, and `POST /api/v1/admin/providers/models` to create or edit a custom model with canonical identifier, maximum context, origin provider, harness, and declared capabilities. The API SHALL validate identifiers and reject secret material.

#### Scenario: Read the live catalog
- **WHEN** an authorized operator requests the catalog
- **THEN** the response includes current registry entries and diagnostic state without project credentials or tokens

#### Scenario: Register a custom model
- **WHEN** an authorized operator submits `deepseek-chat`, `deepseek-reasoner`, or `openrouter/deepseek/deepseek-r1` with valid metadata
- **THEN** the model is created or updated idempotently under its canonical provider/harness route

#### Scenario: Reject secret-bearing model metadata
- **WHEN** a custom model payload contains a token, private key, or credential value
- **THEN** the request is rejected and no secret is written to PostgreSQL or logs

### Requirement: Credential and harness diagnostic
The system SHALL provide authenticated, non-secret diagnostic facts for configured model-provider credentials and harness availability, including permission, command-version, and last-observed facts where the configured provider exposes them. It SHALL expose `POST /api/v1/admin/providers/{provider}/test` for provider IDs represented in the administrative model catalog and configured at runtime. The endpoint SHALL use only an explicitly supported bounded check that does not invoke model inference or materially consume provider budget; it SHALL report an unavailable status when no such check exists. A diagnostic response SHALL include a status, latency in milliseconds when a check ran, and sanitized detail. A failed or unobservable diagnostic SHALL NOT authorize execution. Diagnostics SHALL NOT persist or return secret values, authorization headers, raw provider response bodies, or unsanitized exception text.

#### Scenario: Valid credential diagnostic
- **WHEN** an authenticated operator tests a configured catalog provider and its supported non-inference authentication check succeeds
- **THEN** the response reports success, the measured latency, and non-secret diagnostic detail for that provider

#### Scenario: Invalid credential diagnostic
- **WHEN** an authenticated operator tests a configured catalog provider and the provider rejects its credential
- **THEN** the response reports failure with sanitized actionable detail, does not expose credential material, and does not authorize execution

#### Scenario: Unsupported inexpensive check
- **WHEN** an authenticated operator tests a configured catalog provider for which no bounded non-inference check is supported
- **THEN** the response reports unavailable without attempting an inference or another costly operation

#### Scenario: Reject an unconfigured provider
- **WHEN** an authenticated operator tests a provider ID that is absent from the model catalog or runtime configuration
- **THEN** the endpoint rejects the request without dispatching a provider operation

#### Scenario: Require an authenticated operator
- **WHEN** a request to test a provider has no valid authorized operator session
- **THEN** the endpoint rejects the request and performs no diagnostic

#### Scenario: Sanitize provider failure data
- **WHEN** a provider response or exception contains a token, key, credential, authorization header, or raw body
- **THEN** the diagnostic response contains only a bounded sanitized status/detail and latency, with no secret-bearing source text

### Requirement: Operator-controlled model enablement
Each provider-model registry entry SHALL persist an operator-controlled `is_enabled` state independently from `discovery_status`. Existing entries SHALL default to enabled during migration to preserve their prior operator availability. The administrative catalog SHALL expose the persisted state, and an authenticated version-checked operation SHALL enable or disable an entry and return its persisted state and version. Changing this state SHALL NOT alter discovery status or diagnostic evidence. Disabled models SHALL remain visible in the catalog but SHALL NOT be accepted for new role assignments or resolved for execution.

#### Scenario: Disable a catalog model
- **WHEN** an authorized operator disables an enabled model using its current version
- **THEN** the registry persists `is_enabled=false`, increments the version, and returns the disabled model in the catalog with its discovery status unchanged

#### Scenario: Reject a stale toggle
- **WHEN** an operator submits an enablement change with a stale registry version
- **THEN** the operation returns a conflict and preserves the current enabled state and version

#### Scenario: Keep disabled model out of role resolution
- **WHEN** a project role references a model whose operator state is disabled
- **THEN** profile validation or runtime resolution rejects the model while preserving the project profile and discovery diagnostic

#### Scenario: Re-enable a model without rewriting discovery
- **WHEN** an authorized operator enables a disabled model using its current version
- **THEN** the registry persists `is_enabled=true` while retaining the existing `discovery_status` and diagnostic evidence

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

### Requirement: Operator-triggered catalog refresh in the authenticated PWA
The authenticated administration UI SHALL expose a deliberate catalog-refresh action that invokes exactly one existing `POST /api/v1/admin/providers/refresh` request per activation, displays real server outcomes, and SHALL NOT alter operator enablement or project configuration.

#### Scenario: Refresh from the Models tab
- **GIVEN** an authenticated operator is on Administración / Modelos y Proveedores, tab Modelos
- **WHEN** the operator activates the accessible «Refrescar catálogo» action beside «Catálogo de Modelos»
- **THEN** the UI sends exactly one authenticated `POST /api/v1/admin/providers/refresh`, disables the action while it is pending, displays progress, and updates the AG Grid from the authorized catalog returned or reloaded after discovery

#### Scenario: Successful or partial discovery result
- **GIVEN** the refresh endpoint returns a successful response containing provider discovery statuses
- **WHEN** the refresh request completes
- **THEN** the UI reports an understandable result using the statuses actually returned by the server, preserves filters, pagination, and existing toggles, and does not enable models or change project profiles on its own

#### Scenario: Refresh failure or expired session
- **GIVEN** the refresh endpoint returns an HTTP error, an expired-session response, or one or more unavailable providers
- **WHEN** the refresh request completes
- **THEN** the UI explicitly reports failure or partial availability without fabricating success or exposing secrets, preserves the previous catalog where appropriate, re-enables the action so the operator can retry, and creates no run

#### Scenario: Repeated activation is guarded
- **GIVEN** a catalog refresh request is pending
- **WHEN** the operator clicks the refresh action again
- **THEN** the UI does not send a second refresh request and keeps the action disabled until the first request settles

#### Scenario: Other administration behavior is unaffected
- **GIVEN** the catalog contains enabled and disabled models and saved project profiles
- **WHEN** the operator performs a catalog refresh
- **THEN** only discovery evidence is refreshed through the supported endpoint, no periodic refresh or connection test is started, no model inference is invoked, and existing AG Grid filters, pagination, toggles, enablement policy, and project state remain usable and unchanged
