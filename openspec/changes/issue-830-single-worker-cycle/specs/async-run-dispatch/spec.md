# Delta for async-run-dispatch

## MODIFIED Requirements

### Requirement: Isolated background execution

The system SHALL execute an accepted or scheduler-delivered Run through one canonical worker entry outside the selecting transaction. The worker SHALL open a fresh bounded PostgreSQL session, load the durable Run identity and project binding, instantiate `NativeOrchestrationCoordinator` with existing dependencies, and commit the explicit outcome. The scheduler SHALL select and deliver only; it SHALL NOT execute a second coordinator path directly.

#### Scenario: Scheduler delivers one Run to the worker

- **GIVEN** the scheduler selected one eligible project and durably reserved its Run delivery
- **WHEN** the worker starts
- **THEN** the worker loads that same Run and invokes the existing coordinator once with its project, issue, repository binding, worktree, stage, adapters, and authorized role profiles
- **AND** the scheduler transaction is closed before provider work begins
- **AND** the persisted outcome identifies whether the Run advanced, waits, or failed and includes a redacted reason when it did not advance.

#### Scenario: Worker commits stage effects independently

- **WHEN** a worker executes an accepted Run and persists a stage transition
- **THEN** the transition and evidence are committed in the worker unit of work and the request session is already closed.

#### Scenario: External failure is observable

- **WHEN** background provider execution fails, times out, or is cancelled
- **THEN** the Run records a truthful classified outcome and the API read model exposes it without reporting a false HTTP disconnect.

#### Scenario: Worker resumes a saved human gate

- **GIVEN** a Run is stopped at a durable human gate with a saved resumable stage
- **WHEN** a later scheduler delivery targets that Run
- **THEN** the worker releases its execution slot after persisting the gate outcome
- **AND** a later authorized delivery resumes the saved stage without relaunching the already-completed delivery.

#### Scenario: API and scheduler share the worker boundary

- **GIVEN** work is submitted through the API or selected by the scheduler
- **WHEN** either path delivers a Run
- **THEN** both use the same worker entry and coordinator construction contract
- **AND** neither path creates a parallel queue, scheduler, or OpenSpec implementation.
