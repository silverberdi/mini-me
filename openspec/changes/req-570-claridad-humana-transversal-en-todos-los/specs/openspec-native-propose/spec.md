# Spec Delta

## ADDED Requirements

### Requirement: Proposal gates explain feasibility decisions in human terms
Every human gate raised during Explore, proposal feasibility, proposal correction or proposal review SHALL expose a clear Spanish functional summary, the exact task, precondition, warning or evidence that requires attention, and a source reference or extract for Change artifacts. Technical identifiers SHALL never be emitted without their corresponding title or description. Each proposed action SHALL explain whether it revises native OpenSpec artifacts, discards the current proposal, preserves the blocker, or permits the next stage, including the resulting durable state; explanatory text SHALL not alter the native workflow question, options or authority.

#### Scenario: Feasibility gate identifies the blocking work
- **WHEN** proposal feasibility cannot establish an executable path and pauses for the operator
- **THEN** the gate names the functional blocker in Spanish, lists each affected task or precondition with complete text, and links or points to the relevant proposal, spec or task source
- **AND** a raw task number, precondition code or SHA is not shown in isolation.

#### Scenario: Proposal decision states its consequence
- **WHEN** the operator receives options to update, continue, reject or otherwise resolve proposal work
- **THEN** every option states what native workflow action will run, what proposal information will be retained or discarded, and whether Apply remains blocked or becomes eligible after reassessment
- **AND** the canonical native response values remain unchanged.

#### Scenario: Review-related proposal gate preserves evidence context
- **WHEN** a proposal review discrepancy or clarification is raised
- **THEN** the gate describes the violated requirement, observed evidence and required decision in plain Spanish, with the affected artifact location or extract
- **AND** it does not reduce the discrepancy to an internal verdict, code or hash alone.
