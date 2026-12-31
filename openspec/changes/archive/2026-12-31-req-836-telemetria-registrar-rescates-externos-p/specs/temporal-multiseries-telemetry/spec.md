# Spec Delta

## ADDED Requirements

### Requirement: External rescue outcomes in autonomy projection
The autonomy projection SHALL distinguish confirmed external rescues, Watchdog recoveries, governance authorizations, and unconfirmed attempts using only immutable evidence linked to the same Run and stage.

#### Scenario: Confirmed external rescue excludes only its stage
- **GIVEN** a completed Run has a confirmed external rescue for one traversed stage and autonomous evidence for two other stages
- **WHEN** autonomy is projected
- **THEN** the rescued stage is excluded from the autonomous numerator
- **AND** the other stages remain eligible for the autonomous numerator
- **AND** the projection does not collapse the whole Run to zero percent

#### Scenario: Watchdog recovery remains distinct
- **GIVEN** a Run has a successful deterministic Watchdog recovery without an external intervention
- **WHEN** autonomy outcomes are projected
- **THEN** the recovery is shown as Watchdog recovery
- **AND** it is not labeled as an external rescue or attributed to the Watchdog agent identity as an external actor

### Requirement: Actor and coverage disclosure
The autonomy projection SHALL show an actor breakdown for confirmed external rescues when supported and SHALL disclose incomplete or unverified coverage when out-of-band interventions cannot be observed through the authorized registry.

#### Scenario: Actor breakdown uses recorded evidence
- **GIVEN** two confirmed external rescues have distinct recorded actors and linked result evidence
- **WHEN** the corresponding autonomy bucket is projected
- **THEN** the bucket exposes the confirmed rescue count grouped by those actors
- **AND** it keeps governance and Watchdog outcomes in separate categories

#### Scenario: Missing out-of-band coverage is explicit
- **GIVEN** the system cannot observe interventions outside the authorized registry for a Run or bucket
- **WHEN** the autonomy projection is requested
- **THEN** it marks coverage as incomplete or unverified
- **AND** it does not infer that no external rescue occurred

### Requirement: No retrospective or temporal rescue attribution
The autonomy projection SHALL NOT infer an external rescue from agent identity, event absence, temporal proximity, or a record belonging to another Run or stage.

#### Scenario: Nearby unrelated event is not attributed
- **GIVEN** an intervention record occurs near a Run transition but lacks a same-Run and same-stage result link
- **WHEN** the projection evaluates that transition
- **THEN** it leaves the transition unconfirmed or unverified
- **AND** it does not change the autonomous count or credit the actor

#### Scenario: Replayed record preserves the metric
- **GIVEN** a confirmed external rescue record is submitted again with the same idempotency ID
- **WHEN** the projection is recomputed
- **THEN** the event and rescue count remain single
- **AND** no additional stage is removed from the autonomous numerator
