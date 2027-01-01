# Spec Delta

## ADDED Requirements

### Requirement: Initial admission does not block independent project sweeps

The Scheduler SHALL hand each newly eligible project to the existing durable worker boundary after its admission transaction, and SHALL continue evaluating independent authorized projects without awaiting the first project's native execution.

#### Scenario: A active does not prevent B admission
- **GIVEN** project A has been admitted and its controlled executor remains active while project B has an older eligible issue
- **WHEN** one Scheduler sweep evaluates the authorized projects
- **THEN** B is admitted through the same durable boundary while A remains active
- **AND** no project has more than one active Run

#### Scenario: Repeated sweep does not duplicate admission
- **GIVEN** A and B each have one active admitted Run and their worker deliveries remain observable
- **WHEN** the Scheduler consumer is recreated and performs another sweep
- **THEN** it creates no second Run or effective delivery for either project
- **AND** the per-project FIFO order is unchanged
