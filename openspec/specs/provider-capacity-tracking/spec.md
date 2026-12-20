# Provider Capacity Tracking Specification

## Purpose

Tracks primary provider health, normalized outcome classification, rate limits, quota exhaustion windows, and verified capacity reset probing in PostgreSQL.

## Requirements

### Requirement: Structured primary provider outcome classification
For every invocation in a configured primary role, the system SHALL classify the outcome through the standard provider result classes (`success`, `transient_error`, `quota_limit`, `rate_limit`, `auth_error`, `timeout`, `malformed_output`, `cancelled`, `policy_denied`, `unsafe_binding`, `unknown_error`) conforming to `schemas/provider-result.schema.json`, without restricting primary eligibility to named vendors. Outcome evidence SHALL distinguish the role, execution harness, billing provider, and canonical effective model. A provider used in the fallback role SHALL remain governed as fallback and SHALL NOT be treated as a primary solely because its billing-provider identity matches a primary integration.

#### Scenario: Quota exhaustion classified and recorded
- **WHEN** a configured primary returns a quota exceeded, out-of-credits, or capacity exhaustion result
- **THEN** the outcome is classified as `quota_limit`, recording the role, execution harness, billing provider, effective model, and capacity reset timestamp only if explicitly signaled by the provider.

#### Scenario: Rate limit classified with retry-after
- **WHEN** a provider returns a temporary 429 rate limit with a `Retry-After` duration
- **THEN** the outcome is classified as `rate_limit` with the normalized `retry_after` duration recorded without marking the provider permanently exhausted.

#### Scenario: Normal domain verdicts do not degrade provider health
- **WHEN** an agent execution completes successfully and returns a domain verdict such as `CHANGES_REQUIRED` or lists code review findings
- **THEN** the provider transport outcome is classified as `success` and provider health remains `available`.

#### Scenario: Failure types distinguished from quota exhaustion
- **WHEN** a provider fails due to invalid authentication, a network timeout, or a CLI process crash
- **THEN** the outcome is classified under its specific class (`auth_error`, `transient_error`, `timeout`) and the system SHALL NOT treat it as quota exhaustion.

#### Scenario: Malformed provider output fails closed
- **WHEN** a provider returns unparseable or ambiguous output that cannot be reliably classified
- **THEN** the system classifies the result as `malformed_output`, logs the diagnostic evidence, and SHALL NOT falsely mark the provider available or exhausted.

#### Scenario: OpenCode primary outcome remains distinct from fallback
- **GIVEN** OpenCode/OpenRouter is configured as the primary for a stage
- **WHEN** its real invocation succeeds or returns a provider error
- **THEN** the result is classified against that primary role and its billing provider and model identities, while a separate OpenRouter fallback invocation remains governed by fallback policy.

### Requirement: Capacity windows and health persistence
The system SHALL persist primary-provider health state (`available`, `temporarily_unavailable`, `exhausted`, `degraded`) and capacity windows in PostgreSQL for any configured primary billing provider, without a fixed provider-name allowlist. Health SHALL remain attributable to the billing provider; capacity evidence SHALL additionally be bound to the effective model, hashed account identity, and provider-reported quota scope when those are available. Capacity evidence SHALL be accepted only from a registered provider adapter's verified source, SHALL expire after 60 seconds, and SHALL NOT infer available capacity from a model catalog or aggregate account balance. Fallback-role and audit executions SHALL NOT update a provider's primary health solely by sharing its provider name. For a missing or expired observation, the system SHALL show the operator its scope, age, reason, cooldown, and next eligible probe time and SHALL offer an explicit, operator-triggered capacity-probe action only when an authorized budget reservation and enforceable probe limits are available. A probe SHALL NOT be launched automatically by a scheduler tick.

#### Scenario: Explicit provider quota reset signal captured
- **WHEN** a configured primary provider response includes an explicit reset timestamp and quota scope
- **THEN** the system persists the exact reset time and the observed provider/model/account/quota-scope identity without inventing values.

#### Scenario: Unknown reset window handled safely
- **WHEN** a primary provider is exhausted but supplies no reset timestamp
- **THEN** the system records the quota exhaustion with `capacity_reset_at` set to null and keeps the affected provider/model scope ineligible until explicit verified reevaluation.

#### Scenario: Provider health status updated in PostgreSQL
- **WHEN** a configured primary provider encounters consecutive failures or transitions operational states
- **THEN** the provider's health record is updated with current status, failure count, last result class, and timestamps while invocation evidence retains the harness and effective model.

#### Scenario: Non-primary providers excluded from capacity tracking
- **WHEN** audit or fallback-role executions occur, including DeepSeek Direct audit or OpenRouter fallback
- **THEN** the system SHALL NOT mutate primary health or capacity for a provider merely because the execution shares that billing-provider identity; audit lifecycle remains owned by its audit subsystem.

#### Scenario: OpenRouter primary uses bounded model-scoped evidence
- **GIVEN** OpenCode/OpenRouter is configured as a primary for an exact model and account
- **WHEN** the system evaluates bounded capacity
- **THEN** a verified provider observation or a real successful invocation for that model/account/quota scope, no older than 60 seconds, may establish fresh evidence; `/models` availability and aggregate `/credits` balance alone SHALL NOT establish capacity.

#### Scenario: Missing or stale capacity evidence blocks dispatch
- **GIVEN** no verified capacity signal exists for the exact configured model/account/scope, or its 60-second validity has expired
- **WHEN** the stage is prepared for dispatch
- **THEN** the stage is rejected before claim with the precise missing or stale evidence reason and no model is substituted.

#### Scenario: Cold start obtains evidence through an explicitly authorized probe
- **GIVEN** a newly configured model/account has no capacity observation, or its observation has expired
- **AND** a fresh verified price, an explicit probe spend authorization, and enforceable probe limits are available
- **WHEN** the operator explicitly requests a capacity probe
- **THEN** Mini Me dispatches only the bounded, budget-reserved probe, records its provider/model/account/scope, result, and cost, and does not claim or start the requested project stage
- **AND** a successful probe yields a matching capacity observation valid for 60 seconds

#### Scenario: Cold-start probe is unavailable or rejected
- **GIVEN** no probe authorization, verified price, required execution limit, or cooldown eligibility is available
- **WHEN** the operator views or requests capacity evidence
- **THEN** the system shows the precise missing condition and when a probe can next be requested, performs no provider call, and leaves no stage invocation claim

#### Scenario: Expired evidence can be renewed only by an operator action
- **GIVEN** an observation is older than 60 seconds and the provider/model scope is past the configured probe cooldown
- **WHEN** the operator explicitly requests renewal
- **THEN** Mini Me performs a budget-reserved bounded probe and replaces the expired evidence only after observing the provider result
- **AND** no scheduler tick launches a paid probe automatically

#### Scenario: Failed probe preserves an actionable state
- **GIVEN** an authorized bounded probe returns a provider error, timeout, or ambiguous result
- **WHEN** the observation is persisted
- **THEN** the scope remains ineligible, the result and next eligible probe time are shown, and no project-stage attempt is left `STARTED` or silently paused by the probe

### Requirement: Verified capacity reset probing
The system SHALL treat `capacity_reset_at` strictly as a scheduling eligibility hint and SHALL NOT mark a provider `available` upon window expiration without verified positive evidence from an availability probe. Availability probing SHALL be governed by deterministic, configurable cooldown and backoff so that an unavailable provider is never probed once per scheduler tick, and unknown reset timing SHALL NOT imply immediate or continuous probing.

#### Scenario: Reset time elapsed and provider still exhausted
- **WHEN** the current time passes a provider's `capacity_reset_at` and the verification probe returns `quota_limit`
- **THEN** the provider remains in `exhausted` state and the scheduler remains in `DRAIN` or `WAIT`.

#### Scenario: Reset time elapsed with transient probe failure
- **WHEN** `capacity_reset_at <= now` and an availability probe encounters a `transient_error` or network timeout
- **THEN** the system keeps the provider in its non-available status, logs the probe diagnostic, and does NOT transition the provider to `available`.

#### Scenario: Reset time elapsed with verified provider available
- **WHEN** `capacity_reset_at <= now` and a provider-specific verification probe succeeds or a verified fresh success signal is received for the required scope
- **THEN** the system transitions that scope to `available`, clears its exhaustion state, resets the probe backoff state, and signals the scheduler to recompute its mode.

#### Scenario: Known future reset time suppresses probing before the window
- **WHEN** a provider is unavailable with a known future `capacity_reset_at`
- **THEN** the system SHALL NOT execute an availability probe before that reset window, regardless of scheduler tick count.

#### Scenario: Unknown reset time does not cause continuous probing
- **WHEN** a provider is unavailable with an unknown `capacity_reset_at`
- **THEN** the system SHALL NOT treat the provider as immediately probe-eligible; the next probe SHALL be governed by the configured cooldown/backoff bound, not by scheduler tick cadence.

#### Scenario: Probe frequency bounded across many scheduler cycles
- **WHEN** the scheduler executes many consecutive cycles while a provider remains unavailable
- **THEN** the number of availability probes for that provider SHALL remain within the configured cooldown/backoff bound and SHALL NOT approach one probe per scheduler cycle.

#### Scenario: Failed recovery probe delays the next probe
- **WHEN** a recovery probe fails while a provider remains unavailable
- **THEN** the system SHALL record the probe failure and delay the next probe by the configured backoff interval, up to the configured maximum.

#### Scenario: Successful recovery probe resets backoff
- **WHEN** a recovery probe succeeds and transitions a provider scope to `available`
- **THEN** the system SHALL reset the probe backoff state so a subsequent exhaustion episode starts from the base interval.

### Requirement: Non-inference readiness checks and expensive probe governance
The system SHALL distinguish provider local readiness (executable present) and authentication readiness from provider inference capacity, and SHALL NOT use an inference-consuming operation as a frequent availability heartbeat. Any probe that can consume provider/model quota SHALL be explicitly classified as expensive, SHALL require an explicit budget reservation and authorization before execution, SHALL be rate-limited by the configured cooldown/backoff, SHALL never run once per scheduler tick, SHALL NOT consume implementation retry budget, and SHALL leave observable evidence. A cold-start or expired-evidence probe SHALL be an explicit operator action, SHALL use one bounded request with configured timeout and token/cost ceilings, and SHALL NOT require or claim the project-stage invocation it is intended to unblock.

#### Scenario: Missing executable fails readiness without inference
- **WHEN** a configured integration's CLI executable is not present or not resolvable
- **THEN** readiness evaluation SHALL fail with a local, deterministic reason (for example `misconfigured` or `unreachable`) WITHOUT dispatching an inference-consuming probe.

#### Scenario: Authentication unavailable yields truthful auth_required
- **WHEN** a provider's local authentication/readiness check reports that authentication is unavailable
- **THEN** the system SHALL reflect a truthful `auth_required` outcome and SHALL NOT run an inference-consuming probe or claim capacity availability.

#### Scenario: Readiness checks are non-inference and quota-free
- **WHEN** provider readiness is evaluated
- **THEN** the checks used SHALL be local and non-inference (executable presence and authentication/readiness status) and SHALL NOT consume provider/model quota.

#### Scenario: Readiness success does not prove recovered capacity
- **WHEN** an exhausted provider's non-inference readiness/auth check succeeds but no inference-capacity recovery evidence is available
- **THEN** the system SHALL NOT transition it to `available`; it SHALL preserve the exhausted/unknown-capacity state until verified inference-capacity recovery evidence is produced.

#### Scenario: Expensive probes are explicitly classified
- **WHEN** a probe can consume provider/model quota
- **THEN** it SHALL be identified as an expensive capacity probe, hold a budget reservation within an explicit authorization, and be governed by the expensive-probe cooldown/backoff.

#### Scenario: Expensive probes are rate-limited and observable
- **WHEN** an expensive probe is executed
- **THEN** the system SHALL enforce the configured cooldown/backoff bound and per-window maximum and SHALL persist an observable event recording provider, model, scope, probe kind, timestamp, outcome, and reservation identity.

#### Scenario: Concurrent expensive-probe reservations do not exceed the per-window maximum
- **WHEN** multiple independent scheduler/service instances concurrently evaluate and reserve an expensive probe for the same provider/model/scope at the same eligibility boundary
- **THEN** reservation SHALL be atomic across PostgreSQL sessions so no more than the policy-authorized number of probes dispatches and the persisted per-window probe count SHALL NOT exceed its configured maximum.

#### Scenario: Provider recovery does not consume implementation retry budget
- **WHEN** an availability/recovery probe is executed
- **THEN** it SHALL NOT decrement or consume any implementation attempt retry budget and SHALL NOT create a Run or Job separate from the explicitly authorized probe record.
