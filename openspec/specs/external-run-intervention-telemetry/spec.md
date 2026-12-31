# external-run-intervention-telemetry Specification

## Purpose

Conserva y clasifica de forma verificable las intervenciones técnicas externas que destraban un Run, usando el registro durable existente sin ejecutar rescates ni crear una autoridad paralela.

## Requirements

### Requirement: Authenticated external intervention records
The system SHALL accept one authenticated and authorized append-only intervention record in the existing durable Run event/action registry with an idempotency ID, project, Run, stage, optional attempt, actor, optional declared agent, reason, action, timestamp, and sanitized evidence reference.

#### Scenario: Record a valid external intervention
- **GIVEN** an authenticated actor is authorized to record an intervention for a Run
- **WHEN** the actor submits the required Run, stage, action, reason, and sanitized evidence fields
- **THEN** the system persists one durable record with the supplied idempotency ID and immutable timestamp
- **AND** the record identifies the project and Run and includes the optional attempt and declared agent when present

#### Scenario: Reject a cross-project or mismatched-stage record
- **GIVEN** the submitted Run does not belong to the selected project or the stage does not correspond to that Run
- **WHEN** the actor attempts to record the intervention
- **THEN** the system rejects the record before persistence
- **AND** it does not mutate Run state or execute a rescue action

### Requirement: Audit-only intervention boundary
Recording an external intervention SHALL append evidence only and SHALL NOT transition the Run, dispatch an agent, execute a rescue, alter claims, or answer a governance gate.

#### Scenario: Audit registration has no operational side effect
- **GIVEN** a valid intervention record describes an action that could unblock a Run
- **WHEN** the record is accepted
- **THEN** the system appends the audit fact
- **AND** the Run state, stage claim, candidate, and dispatch state remain unchanged

### Requirement: Idempotent intervention identity
The system SHALL return the prior result and retain one event when an intervention is submitted again with the same idempotency ID and target identity, and SHALL reject a conflicting reuse of that ID.

#### Scenario: Repeated registration does not duplicate evidence
- **GIVEN** an intervention record with a given idempotency ID is already persisted for a Run and stage
- **WHEN** the same record is submitted again
- **THEN** the system returns the existing result
- **AND** it creates no duplicate event or metric

#### Scenario: Conflicting idempotency reuse is rejected
- **GIVEN** an idempotency ID is already bound to a different Run, project, or stage
- **WHEN** a new record reuses that ID
- **THEN** the system rejects the request as an identity conflict
- **AND** it preserves the original record unchanged

### Requirement: Evidence-bound intervention classification
The system SHALL classify an external intervention as confirmed only when an action and evidence of its result are linked to the same Run and stage; otherwise it SHALL retain the record as an attempt or unverified observation without retrospective attribution.

#### Scenario: Same-run action and result confirm a rescue
- **GIVEN** an intervention record and observable result evidence refer to the same Run, stage, and attempt when available
- **WHEN** the classification is evaluated
- **THEN** the intervention is classified as a confirmed external rescue
- **AND** the actor breakdown may expose the actor when its evidence is present

#### Scenario: Ambiguous or insufficient evidence is not confirmed
- **GIVEN** the action has no linked result, another mechanism advanced the Run, or evidence refers to a different Run or stage
- **WHEN** the classification is evaluated
- **THEN** the record is classified as attempt, unverified, or ambiguous
- **AND** no agent is credited with a confirmed rescue

### Requirement: Shared authorized rescue guidance
Codex, Antigravity, and other configured assistants SHALL use the same authorized operational guidance for locating a Run and registering an intervention; reading logs, recommending changes, normal governance approval, and an Antigravity action performed as Watchdog SHALL NOT count as an external rescue.

#### Scenario: Assistants use the same registration path
- **GIVEN** a configured assistant receives a rescue request or a supported rescue alias
- **WHEN** it locates the Run and records the intervention
- **THEN** it uses the shared authorized guidance and durable registration path
- **AND** it does not introduce a new command parser

#### Scenario: Negative cases remain outside confirmed rescues
- **GIVEN** an assistant only diagnoses, recommends, approves governance, fails to unblock the Run, or acts under Watchdog authority
- **WHEN** the resulting record is classified
- **THEN** it is not a confirmed external rescue
- **AND** insufficient evidence is surfaced as unverified rather than autonomous
