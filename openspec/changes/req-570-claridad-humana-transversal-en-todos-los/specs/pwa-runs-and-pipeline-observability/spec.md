# Spec Delta

## ADDED Requirements

### Requirement: Every human gate is understandable in the operator interface
The Dashboard and Trabajo actual SHALL present every current human gate with a concise explanation in clear Spanish of what happened functionally, why the operator is being asked to decide, and what stage or operation is affected. The presentation SHALL describe each `affected_items` or `pending_items` entry with its number or name and complete task or requirement text, and SHALL provide a navigable artifact reference or relevant extract when the source is a Change file. Technical identifiers such as task numbers, preconditions or candidate SHAs SHALL NOT appear alone; they SHALL be accompanied by their title, explanatory text or direct source reference. Each option SHALL state the concrete action, what will be applied or discarded, and the durable project or Run state expected after the choice. The original workflow question and machine-action values SHALL remain available and distinguishable from this explanation.

#### Scenario: Current gate explains functional context and affected work
- **WHEN** the operator opens any unresolved gate from Dashboard or Trabajo actual
- **THEN** the interface shows what happened, why attention is required, the affected stage, and every pending or affected item with its full human-readable text and a source link or extract when applicable
- **AND** no task number, precondition, SHA or other internal identifier is presented without context.

#### Scenario: Options communicate real consequences
- **WHEN** the gate offers more than one operator action
- **THEN** each option explains the concrete action, what it applies or discards, and the state that will remain persisted after acceptance
- **AND** the original response value remains available for the authorized response path.

#### Scenario: Legacy or incomplete enrichment fails safely
- **WHEN** a gate lacks one or more enriched descriptions or contains an unresolvable technical reference
- **THEN** the interface uses an orderly readable fallback that identifies the missing detail
- **AND** it does not invent a title, consequence, source link, approval or transition.
