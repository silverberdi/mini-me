# Spec Delta

## ADDED Requirements

### Requirement: Apply and Verify gates explain recovery and verification consequences
Every human gate raised during Apply, Apply checkpoint recovery or Verify SHALL expose a clear Spanish explanation of the functional situation, the stage and candidate affected, the complete text of pending or failed tasks and checks, and navigable source references or relevant extracts when those elements come from the Change. Candidate SHAs, attempt counts, task identifiers and test names SHALL be contextualized rather than shown as isolated machine data. Each recovery or verification option SHALL explain what will be retried, preserved, deferred or discarded, the evidence still required, and the durable Run/Change state that follows; fail-closed behavior and original native response authority SHALL remain unchanged.

#### Scenario: Apply escalation explains pending work and recovery effect
- **WHEN** Apply reaches an escalation or exhausted recovery gate
- **THEN** the operator sees the functional cause, attempts and limit, candidate context, test outcomes, and each pending task with its complete task text and source reference
- **AND** every option says whether it starts a bounded recovery, preserves the candidate, or leaves the Run stopped for review.

#### Scenario: Verify discrepancy identifies evidence and required correction
- **WHEN** Verify or a related review raises a gate because a check or acceptance criterion is not proven
- **THEN** the gate names the criterion in clear Spanish, shows the observed result and the missing or failed evidence, and links or points to the relevant task, spec or check
- **AND** a test identifier, SHA or internal status is never the only explanation.

#### Scenario: Recovery information is incomplete
- **WHEN** logs, source extracts or candidate evidence are unavailable
- **THEN** the gate explicitly says which information is unavailable and keeps the Run fail-closed
- **AND** it does not offer an ungrounded continuation or claim that a task passed.
