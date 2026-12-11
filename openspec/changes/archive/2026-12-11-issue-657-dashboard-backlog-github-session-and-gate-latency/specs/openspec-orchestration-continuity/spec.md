## ADDED Requirements

### Requirement: Resumed Run projection clears the resolved gate before stage completion
When orchestration claims and resumes a Run after accepting its current human-gate response, the system SHALL durably transition that Run out of the resolved `NEEDS_HUMAN` state before invoking or awaiting the resumed stage. The resolved question SHALL no longer appear as the active gate, while the accepted response remains recorded for audit and idempotent replay. A different gate raised by the resumed stage SHALL remain visible as the current gate.

#### Scenario: Accepted gate response starts the same Run
- **GIVEN** a current human gate has an accepted, durably identified operator response
- **WHEN** the coordinator or Scheduler claims the same Run for resumption
- **THEN** the Run projection no longer reports the resolved gate and exposes the resumed execution state before the stage finishes
- **AND** the resolved response remains linked to that gate for idempotent replay

#### Scenario: Resumed stage raises a new human gate
- **GIVEN** the prior gate was resolved and the same Run resumed
- **WHEN** the resumed stage produces a new `HUMAN_REQUIRED` outcome
- **THEN** the new gate replaces the resolved gate as the current question
- **AND** the UI exposes only the new gate and its current options

#### Scenario: Response acceptance does not erase a gate before resumption
- **GIVEN** a response is accepted but no worker has yet claimed the Run for resumption
- **WHEN** the Run projection is read
- **THEN** the system retains the pending gate or presents an explicit accepted/resuming state
- **AND** it does not imply that the workflow resumed before that transition is observed

### Requirement: Single-option non-authorization gates auto-apply without pausing
When orchestration evaluates a gate candidate, it SHALL consult an explicit eligibility policy keyed by gate type and validated payload before automatic application. Exactly one deterministic option is necessary but not sufficient. Only a policy explicitly marked eligible, with no explicit human-authorization or free-text requirement, MAY be auto-applied. Missing, malformed, or non-eligible policy SHALL fail closed to `NEEDS_HUMAN`. Auto-applied decisions SHALL be recorded in the Run's audit history and counted against the existing retry/attempt limits. If repeated auto-application reaches those limits, orchestration SHALL use the existing escalation path or fail-closed outcome and SHALL NOT continue auto-applying indefinitely or bypass/reset the limits.

#### Scenario: Gate with one deterministic option auto-applies
- **GIVEN** a stage raises a non-authorization gate with exactly one option and no free-text requirement
- **WHEN** orchestration processes that gate candidate
- **THEN** the single option is auto-applied and recorded in the Run's gate audit history
- **AND** the Run continues without pausing in `NEEDS_HUMAN` or presenting an operator modal

#### Scenario: Gate requiring authorization or choice still pauses
- **GIVEN** a gate requires explicit human authorization, free-text input, or presents two or more distinct options
- **WHEN** orchestration processes that gate
- **THEN** the Run transitions to `NEEDS_HUMAN` and exposes the current question and options to the operator

#### Scenario: One option does not override an explicit human-authorization policy
- **GIVEN** a gate has exactly one option but its type/payload policy requires physical or other explicit human authorization
- **WHEN** orchestration processes the gate
- **THEN** the gate is not auto-applied
- **AND** the Run remains in `NEEDS_HUMAN` with the current question and options

#### Scenario: Missing or invalid eligibility policy fails closed
- **GIVEN** a gate has exactly one option but no valid explicit auto-application policy matches its type and payload
- **WHEN** orchestration evaluates the gate
- **THEN** the gate is not auto-applied
- **AND** the Run pauses in `NEEDS_HUMAN` for operator resolution

#### Scenario: Repeated auto-applied gate respects Run attempt limits
- **GIVEN** an eligible single-option retry/continue gate repeats without progress
- **WHEN** the existing Run attempt or retry limit is reached
- **THEN** orchestration follows the existing escalation path or fail-closed outcome
- **AND** it does not auto-apply again beyond the limit or reset/bypass the counter
