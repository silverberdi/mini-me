# Spec Delta

## MODIFIED Requirements

### Requirement: Circular admission across authorized projects

The scheduler SHALL consider only projects that are administratively usable, prepared, globally permitted, not effectively paused, locally unblocked, and authorized with `execution_policy.is_executor=true`. It SHALL preserve each project's FIFO by GitHub creation time with stable ID tie-break. In normal mode it SHALL admit authorized projects independently and SHALL NOT rotate projects by latest Run or impose a global turn.

#### Scenario: Three projects rotate one issue at a time
- **GIVEN** projects A, B, and C are authorized and each has two eligible GitHub issues
- **WHEN** six runs complete through the normal lifecycle
- **THEN** each project admits its oldest issue before its next issue
- **AND** independent projects may overlap when no explicit shared capacity blocks them
- **AND** no two issues from the same project bypass that project's FIFO

#### Scenario: Paused or blocked project is skipped without reordering its FIFO
- **GIVEN** B is paused or its oldest issue is locally blocked
- **WHEN** the scheduler evaluates the projects
- **THEN** it admits no B issue and may continue with other eligible projects
- **AND** B's issue order and state remain unchanged

### Requirement: Durable turn continuation without a rotation queue

The scheduler SHALL reconcile interrupted Runs through the existing coordinator and durable dispatcher before fresh admission. It SHALL use no rotation table, cursor, Round Robin history, or parallel scheduler. When sequential fallback is enabled, its single global effective dispatch limit SHALL be enforced by the existing durable dispatcher claim authority.

#### Scenario: Restart resumes after the last durable project
- **GIVEN** the latest completed or interrupted run belongs to A and no run is active
- **WHEN** the service recovers
- **THEN** it reconciles any recoverable interrupted Run before fresh admission
- **AND** it does not derive a next project from a rotation cursor or latest-project turn

#### Scenario: No project can progress
- **GIVEN** sequential fallback is enabled and one project is already effectively dispatched
- **WHEN** another project is evaluated
- **THEN** the other project has a durable wait reason and remains eligible for the next available claim
- **AND** the scheduler does not pause projects, rotate turns, or persist a second queue
