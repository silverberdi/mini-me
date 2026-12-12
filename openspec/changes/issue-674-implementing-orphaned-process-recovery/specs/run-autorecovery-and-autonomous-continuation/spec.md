## ADDED Requirements

### Requirement: Authorized recovery resumes partial implementation on the same Run
When an operator authorizes recovery of an orphaned `IMPLEMENTING` attempt with partial worktree changes, the system MUST validate the current gate, Run, prior attempt, managed worktree, and candidate identity before consuming the authorization. It MUST resume the same Run and implementation stage with the partial worktree preserved, use the existing bounded Apply recovery and progress controls, and record the authorization and resumed attempt in the existing Run event stream. If authorization is stale, mismatched, already consumed, or the candidate/worktree identity has changed, recovery MUST fail closed, preserve the worktree, and not dispatch or advance the Run.

#### Scenario: Operator authorizes preserving and resuming partial work
- **GIVEN** the current gate offers resuming a proven orphaned implementation while preserving its partial worktree
- **AND** the operator submits a valid single-use authorization for that Run and prior attempt
- **WHEN** canonical recovery validates the gate and candidate/worktree identity
- **THEN** it resumes `IMPLEMENTING` on the same Run with the partial worktree intact
- **AND** records the authorization and new attempt in the existing Run event stream
- **AND** applies the existing retry and progress limits

#### Scenario: Recovery authorization or identity is invalid
- **GIVEN** the recovery authorization is absent, stale, mismatched, consumed, or bound to a changed worktree/candidate
- **WHEN** recovery attempts to resume the orphaned implementation
- **THEN** the Run remains blocked with a specific actionable reason
- **AND** the worktree is preserved without dispatching an agent or advancing the Run

#### Scenario: Bounded recovery makes no progress or regresses
- **GIVEN** an authorized recovery attempt resumes the same partial candidate
- **WHEN** evidence shows no progress beyond the configured limit or shows a regression
- **THEN** the system stops automatic recovery under the existing continuation policy
- **AND** preserves the candidate and presents the current human gate without marking implementation complete
