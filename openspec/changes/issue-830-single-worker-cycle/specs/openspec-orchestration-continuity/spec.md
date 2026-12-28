# Delta for openspec-orchestration-continuity

## MODIFIED Requirements

### Requirement: Minimal Durable State and Stage Tracking

The system SHALL persist the Run's selected project, admitted issue/change identity, repository/worktree binding, current and resumable stage, effective role profiles, and explicit worker outcome in the existing PostgreSQL Run and event records. A worker restart SHALL reconstruct the coordinator from that durable identity and SHALL NOT create a second active Run or replay a completed stage delivery.

#### Scenario: One Run crosses native stages

- **GIVEN** one admitted Run and its isolated managed worktree
- **WHEN** the worker invokes the native Explore, Propose, Apply, Verify, PR, Sync/Archive and closure methods in order
- **THEN** each observed transition is recorded against the same Run, branch/worktree, candidate and effective execution identity
- **AND** the next stage is selected from the saved durable checkpoint.

#### Scenario: Stage transitions recorded with checkpoint

- **GIVEN** an active orchestration run executing a pipeline stage
- **WHEN** an orchestration stage completes with verifiable evidence
- **THEN** the system updates the Run atomically in PostgreSQL with the new resumable stage and candidate SHA
- **AND** records external action metadata idempotently.

#### Scenario: Stage gate releases the worker

- **GIVEN** a native stage returns a human gate or a recoverable wait
- **WHEN** the worker commits that outcome
- **THEN** the worker stops and releases its slot
- **AND** the Run retains the gate, reason and resumable stage without manufacturing a transition or invoking the next stage.
