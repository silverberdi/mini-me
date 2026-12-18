## ADDED Requirements

### Requirement: Authorized primary invocation budget reservation
Before claiming a billable primary-stage invocation, the system SHALL require an explicit authorized per-stage or per-run spend limit, a verified USD price snapshot for the exact billing provider, account, and canonical model, and enforceable cumulative input-token, output-token, request-count, timeout, and concurrency bounds covering every provider request in that stage, including tool follow-ups and retries. It SHALL reserve an idempotent conservative upper cost bound for the entire stage before dispatch and account for each outbound model request against that shared bound before sending it. If the next request would exceed the remaining authorized stage budget, the system SHALL block that request and terminate or pause the stage with an actionable budget reason. It SHALL settle against authoritative observed usage and release or reconcile the reservation on terminal failure. Missing price, authorization, a supported cumulative execution bound, or remaining budget SHALL block dispatch before claim. Provider credit balance or catalog listing alone SHALL NOT substitute for a Mini Me authorization or capacity observation.

#### Scenario: Authorized primary invocation is reserved
- **GIVEN** a primary model has a verified pricing snapshot, explicit stage/run authorization, supported token and timeout bounds, and sufficient remaining budget
- **WHEN** the stage is prepared
- **THEN** Mini Me reserves the conservative upper cost for the exact run, stage, billing account, and canonical model before dispatch

#### Scenario: Missing pricing or authorization blocks dispatch
- **GIVEN** the model price snapshot is missing, stale, mismatched, or no explicit authorized spend limit applies
- **WHEN** a billable primary stage is prepared
- **THEN** the stage is rejected before claim without dispatch or an invented cost estimate

#### Scenario: Reservation retry is idempotent
- **GIVEN** a budget reservation has been created for a particular invocation identity
- **WHEN** dispatch preparation is retried for that same identity
- **THEN** the existing reservation is reused only if all run, stage, provider, model, account, authorization, and amount-bound identities match

#### Scenario: Provider execution bound is unavailable
- **GIVEN** the configured harness cannot enforce the authorized cumulative request, token, or timeout bound across all model requests in the stage
- **WHEN** the profile is validated or the stage is prepared
- **THEN** the stage is rejected with the missing enforceable bound identified

#### Scenario: Multiple model requests share one cumulative stage budget
- **GIVEN** OpenCode makes multiple model requests during one stage, including requests after tool calls and retries
- **WHEN** the next request's conservative cost would exceed the remaining reserved stage budget
- **THEN** that request is blocked before provider dispatch, prior confirmed usage remains recorded, and the stage reports the exhausted authorized limit

#### Scenario: Repeated tool follow-ups cannot reset the budget
- **GIVEN** a tool call completes and the harness prepares another model request under the same stage invocation
- **WHEN** the request-count, cumulative token, or cumulative USD bound would be exceeded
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
