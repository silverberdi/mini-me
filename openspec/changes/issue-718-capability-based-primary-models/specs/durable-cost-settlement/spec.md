## ADDED Requirements

### Requirement: Authorized primary invocation budget reservation
Before claiming a billable primary-stage invocation, the system SHALL require a verified USD price snapshot for the exact billing provider, account, and canonical model, fresh provider-scoped capacity/model-identity evidence, a configured timeout, and single-invocation ownership. A configured operator spend limit SHALL cap the stage when present; when absent, provider-reported balance/credits SHALL remain purely informational (`max_cost_usd = None`) and SHALL NOT create a local monetary ceiling or veto, even when the informational balance read is absent, zero, or failed. Operator-configured request or token ceilings SHALL be enforced when present; the system SHALL NOT inject synthetic pilot ceilings or defaults for cost, requests, or tokens. It SHALL reserve an idempotent conservative upper cost bound before dispatch and account for every outbound model request, including tool follow-ups and retries, against the same reservation before sending it. Each request SHALL provide a verifiable output bound for cost reservation; provider/model execution limits remain applicable. If the next request would exceed a configured operator limit, the system SHALL block it before provider dispatch and return an actionable budget reason; real provider HTTP rejections (such as `402` or `429`) SHALL propagate faithfully. It SHALL retain observed usage and reconcile the reservation at terminal completion. Missing price, fresh provider capacity/model-identity evidence, timeout, or invocation ownership SHALL block dispatch before claim. Catalog listing alone SHALL NOT substitute for capacity evidence.

#### Scenario: Authorized primary invocation is reserved
- **GIVEN** a primary model has a verified pricing snapshot, fresh provider-scoped capacity/model-identity evidence, a configured timeout, and (when an explicit operator USD ceiling is configured) sufficient remaining budget
- **WHEN** the stage is prepared
- **THEN** Mini Me creates or reuses the durable reservation (`max_cost_usd = None` when no explicit operator USD ceiling is configured) for the exact run, stage, billing account, and canonical model before dispatch

#### Scenario: Missing pricing or provider budget evidence blocks dispatch
- **GIVEN** the model price snapshot or fresh provider-scoped capacity/model-identity evidence is missing, stale, or mismatched (or an explicit operator USD ceiling exceeds provider-reported remaining budget)
- **WHEN** a billable primary stage is prepared
- **THEN** the stage is rejected before claim without dispatch or an invented cost estimate

#### Scenario: Reservation retry is idempotent
- **GIVEN** a budget reservation has been created for a particular invocation identity
- **WHEN** dispatch preparation is retried for that same identity
- **THEN** the existing reservation is reused only if all run, stage, provider, model, account, authorization, and amount-bound identities match

#### Scenario: Configured operator limits remain effective
- **GIVEN** the operator explicitly configures one or more stage cost, request, or token ceilings
- **WHEN** the stage is prepared and model requests are sent
- **THEN** each configured ceiling is enforced cumulatively, and a request that would exceed one is blocked before dispatch

#### Scenario: Provider budget replaces absent pilot limits
- **GIVEN** no operator cost, request, or token ceiling is configured and informational provider-reported balance is small, zero, or unavailable
- **WHEN** an authorized isolated Apply makes requests whose cumulative conservative cost exceeds the informational balance
- **THEN** the stage proceeds without a local USD, request-count, or token ceiling while recording all requests and conservative estimates, stopping locally only if an explicit operator ceiling is exceeded or if the provider itself returns an HTTP rejection (`402`/`429`)

#### Scenario: Provider execution bound is unavailable
- **GIVEN** the configured harness cannot route every model request through the budget gateway, or a request has no verifiable output bound
- **WHEN** the profile is validated or the stage is prepared
- **THEN** the stage is rejected with the missing enforceable bound identified

#### Scenario: Multiple model requests share one cumulative stage budget
- **GIVEN** OpenCode makes multiple model requests during one stage, including requests after tool calls and retries
- **WHEN** the next request's conservative cost would exceed a configured operator USD ceiling
- **THEN** that request is blocked before provider dispatch, prior confirmed usage remains recorded, and the stage reports the exhausted authorized limit

#### Scenario: Repeated tool follow-ups cannot reset the budget
- **GIVEN** a tool call completes and the harness prepares another model request under the same stage invocation
- **WHEN** a configured request/token ceiling or the cumulative USD ceiling would be exceeded
- **THEN** the call is blocked before dispatch and no new per-request allowance is created by the tool transition or retry

### Requirement: Invocation-attributable confirmed cost
The system SHALL associate confirmed usage cost with the invocation and its effective model and billing provider when the provider supplies verifiable attribution. When cost is absent, aggregated, or unverifiable, the system SHALL preserve an explicit unavailable reason and SHALL NOT infer invocation cost from an account balance or invent an amount.

#### Scenario: Provider confirms invocation cost
- **GIVEN** a completed stage invocation returns verifiable cost attributed to its effective model and billing provider
- **WHEN** usage is settled
- **THEN** the confirmed cost is recorded against that invocation with its attribution identity

#### Scenario: Only aggregate balance is available
- **GIVEN** a provider exposes an account balance but no verifiable cost for the invocation
- **WHEN** usage is settled
- **THEN** the invocation cost remains unavailable with a specific reason and the balance is not counted as its cost

#### Scenario: Provider omits usage
- **GIVEN** the invocation completes but the provider reports no attributable usage
- **WHEN** its result is recorded
- **THEN** the system records the model identity and an explicit cost-unavailable reason without fabricating a value
